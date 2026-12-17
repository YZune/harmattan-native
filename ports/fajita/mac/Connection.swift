// SPDX-License-Identifier: GPL-2.0-only
import AppKit
import IOKit
import Observation

struct Configuration: Decodable {
    struct Resident: Decodable { let device: String }
    let python, sessions: String
    let seconds: Int
    let lame: String?
    let resident: Resident?

    static func load() throws -> Self {
        let url = Bundle.main.resourceURL!.appending(path: "desktop.json")
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
}

// Watch the paired USB device, never a tty path left over from a prior cable.
// The helper checks both interface numbers and authenticates before exposing files.
private func attachedDevice(_ serial: String) -> UInt64? {
    var iterator: io_iterator_t = 0
    guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOUSBHostDevice"),
                                      &iterator) == KERN_SUCCESS else { return nil }
    defer { IOObjectRelease(iterator) }
    var match: UInt64?
    while true {
        let node = IOIteratorNext(iterator)
        guard node != 0 else { break }
        defer { IOObjectRelease(node) }
        func property(_ key: String) -> Any? {
            IORegistryEntryCreateCFProperty(node, key as CFString, nil, 0)?.takeRetainedValue()
        }
        guard property("idVendor") as? Int == 7531, property("idProduct") as? Int == 260,
              property("USB Product Name") as? String == "Fajita Harmattan Companion",
              (property("USB Serial Number") ?? property("kUSBSerialNumberString")) as? String == serial else { continue }
        var id: UInt64 = 0
        guard match == nil, IORegistryEntryGetRegistryEntryID(node, &id) == KERN_SUCCESS else { return nil }
        match = id
    }
    return match
}

struct Item: Decodable, Identifiable, Hashable {
    let name: String
    let size: Int64
    let folder: Bool
    var id: String { name }
}

struct Reply: Decodable {
    let event: String
    let length: Int
    var items: [Item]?
    var message: String?
    var error, count, free: Int?
    var persistent: Bool?
}

struct Failure: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
    init(code: Int) {
        self.init([2: "文件夹或文件已不存在，请刷新。", 13: "无法访问该项目。",
                   17: "已有同名项目，请先重命名。", 20: "无法打开这个文件夹。",
                   22: "名称无效，请避免隐藏名称、路径分隔符和控制字符。",
                   27: "单个文件最多 48 MiB，路径最多 1024 字节。",
                   28: "手机可用空间不足，请先导出并清理文件。",
                   5: "读写未确认，请刷新并核对手机上的文件。",
                   30: "手机存储为只读，无法更改文件。",
                   39: "文件夹里还有内容，请先移出或删除其中的文件。",
                   110: "未能及时读取屏幕。"][code] ?? "手机未完成操作（错误 \(code)）。")
    }
}

struct TouchReport: Encodable, Equatable, Sendable {
    enum Phase: String, Encodable, Sendable { case off, on, down, move, up, hold }
    let op = "touch"
    let length = 0
    let phase: Phase
    let points: [Int]

    init(_ phase: Phase, _ points: [Int] = []) {
        self.phase = phase
        self.points = points
    }
}

// Keep the first motion after pressing an edge, then only the newest
// position. Never merge across contact boundaries.
struct TouchQueue {
    private(set) var pending: [TouchReport] = []
    private var moves = 0

    mutating func append(_ report: TouchReport) {
        if report.phase == .off { pending.removeAll() }
        if report.phase == .hold && !pending.isEmpty { return }
        if report.phase == .down { moves = 0 }
        if report.phase == .move { moves += 1 }
        if report.phase == .move && moves > 2 && pending.last?.phase == .move {
            pending[pending.count-1] = report
        } else {
            pending.append(report)
        }
    }

    mutating func take() -> TouchReport? {
        pending.isEmpty ? nil : pending.removeFirst()
    }
}

private struct Query: Encodable {
    let op, path: String
    let length: Int
}

// One newline-terminated header followed by exactly length bytes. Binary file
// contents and pixel buffers never pass through a shell, JSON string or log.
private struct Reader {
    let pipe: FileHandle
    var buffer = Data()

    mutating func next() throws -> (Reply, Data)? {
        while !buffer.contains(10) {
            guard buffer.count < 8 << 20 else { throw Failure("响应头过长。") }
            let chunk = pipe.availableData
            if chunk.isEmpty { return nil }
            buffer.append(chunk)
        }
        let end = buffer.firstIndex(of: 10)!
        let reply = try JSONDecoder().decode(Reply.self, from: buffer[..<end])
        guard (0...(48 << 20)).contains(reply.length) else { throw Failure("响应长度无效。") }
        buffer.removeSubrange(...end)
        while buffer.count < reply.length {
            let chunk = pipe.availableData
            guard !chunk.isEmpty else { throw Failure("数据传输中断。") }
            buffer.append(chunk)
        }
        let payload = Data(buffer.prefix(reply.length))
        buffer.removeFirst(reply.length)
        return (reply, payload)
    }
}

@MainActor @Observable
final class Connection {
    let config = try? Configuration.load()
    var status = ""
    private(set) var resident = false
    private(set) var persistent = false
    @ObservationIgnored private var handled: UInt64?
    var ready = false
    var active = false
    var remainingUntil: Date?
    var error: String?
    var free: Int?
    var activity = ""
    var screenshot: URL?
    var receiving = false
    private(set) var controlling = false
    private let writer = DispatchQueue(label: "org.harmattan.companion.write", qos: .userInteractive)
    @ObservationIgnored private var touches = TouchQueue()
    @ObservationIgnored private var touchPending = false
    private var input: FileHandle?
    private var process: Process?
    private var waiting: CheckedContinuation<(Reply, Data), Error>?
    private var power: NSObjectProtocol?
    private var terminal = false

    var busy: Bool { !activity.isEmpty || receiving }

    func monitor() async {
        guard let serial = config?.resident?.device else { return }
        while !Task.isCancelled {
            if !active && !busy && error == nil {
                let id = await Task.detached(priority: .utility) { attachedDevice(serial) }.value
                if !Task.isCancelled, !active, let id, id != handled {
                    start(attach: true, detected: id)
                }
            }
            do { try await Task.sleep(for: .seconds(1)) } catch { return }
        }
    }

    func start(attach: Bool = false, detected: UInt64? = nil) {
        guard !active, !busy, let config, let folder = Bundle.main.resourceURL else { return }
        if attach {
            guard let serial = config.resident?.device, let id = detected ?? attachedDevice(serial) else {
                status = "未发现支持助手的常驻桌面。请检查 USB 连接及手机系统版本。"
                return
            }
            handled = id
        }
        let proc = Process(), outgoing = Pipe(), incoming = Pipe()
        let log = URL(filePath: config.sessions).appending(path: "\(UUID().uuidString).log")
        guard FileManager.default.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600]),
              let errors = try? FileHandle(forWritingTo: log) else {
            error = "无法创建本次会话记录。"
            return
        }
        proc.executableURL = URL(filePath: config.python)
        proc.arguments = ["-I", "-B", "-u", folder.appending(path: "ports/fajita/mac/session.py").path,
                          folder.appending(path: "desktop.json").path, attach ? "attach" : "boot"]
        proc.standardInput = outgoing
        proc.standardOutput = incoming
        proc.standardError = errors
        do { try proc.run() } catch {
            self.error = "无法启动配对工具。请检查本机 Python 3.12 和助手安装位置。"
            return
        }
        process = proc
        resident = attach
        input = outgoing.fileHandleForWriting
        active = true
        terminal = false
        status = attach ? "正在验证常驻桌面的 USB 连接…" : "正在核验镜像、增强包和私有配对文件…"
        if !attach {
            power = ProcessInfo.processInfo.beginActivity(options: .idleSystemSleepDisabled, reason: "Harmattan USB")
        }
        let handle = incoming.fileHandleForReading
        Task.detached {
            var reader = Reader(pipe: handle)
            do {
                while let (reply, data) = try reader.next() {
                    await self.receive(reply, data)
                }
            } catch {
                try? handle.close()
                if attach { try? outgoing.fileHandleForWriting.close() }
            }
            proc.waitUntilExit()
            await self.ended()
        }
    }

    private func ended() {
        if !terminal { status = "会话工具意外退出，请检查手机状态和本次记录。" }
        disconnect()
        active = false
        resident = false
        input = nil
        process = nil
        if let power { ProcessInfo.processInfo.endActivity(power) }
        power = nil
    }

    func detach() {
        guard resident, active else { return }
        allowControl(false)
        terminal = true
        status = "已断开常驻桌面，手机仍在运行。"
        disconnect()
    }

    private func disconnect() {
        if resident, let handle = input {
            input = nil
            writer.async { try? handle.close() }
        }
        controlling = false
        touches = TouchQueue()
        touchPending = false
        ready = false
        remainingUntil = nil
        free = nil
        persistent = false
        waiting?.resume(throwing: Failure("会话已断开，请检查手机和本次记录。"))
        waiting = nil
        receiving = false
    }

    private func receive(_ reply: Reply, _ data: Data) {
        switch reply.event {
        case "checking": status = "正在核对配对设备、电压与 A/B 槽位…"
        case "booted": status = "手机已应答，正在通过 USB 载入桌面资源…"
        case "desktop": status = "正在启动 PR1.3 桌面和媒体索引服务…"
        case "timer":
            remainingUntil = Date().addingTimeInterval(Double(config?.seconds ?? 0))
        case "ready":
            if !terminal {
                persistent = resident && reply.persistent == true
                ready = true
            }
        case "touch":
            guard ready else { return }
            touchPending = false
            if reply.error != nil {
                touches = TouchQueue()
                controlling = false
                error = "触控已中断，请在手机空闲、画面恢复后重新开启操控。"
            } else {
                flushTouch()
            }
        case "reply":
            guard ready else { return }
            if let free = reply.free { self.free = free }
            let continuation = waiting
            waiting = nil
            receiving = false
            if let code = reply.error { continuation?.resume(throwing: Failure(code: code)) }
            else { continuation?.resume(returning: (reply, data)) }
        case "lost", "ending", "returned", "finished", "failed":
            disconnect()
            switch reply.event {
            case "lost":
                terminal = resident
                status = resident ? "常驻连接中断。请检查 USB 连接，重新接入后会自动连接。" :
                    "数据连接中断，请保持 USB 连接，等待手机返回。"
            case "ending": status = "正在等待手机返回 fastboot，请保持 USB 连接。"
            case "returned": status = "已核对返回设备和 A/B 槽位，正在检查桌面报告…"
            case "finished":
                terminal = true
                status = "本轮已结束，手机已返回 fastboot，A/B 槽位状态未变。"
            default:
                terminal = true
                status = reply.message ?? "未完成配对检查。"
            }
        default: break
        }
    }

    func request(_ op: String, path: String = "", bytes: Data = Data()) async throws -> (Reply, Data) {
        guard ready, let input, waiting == nil else { throw Failure("设备未连接或正在处理其他请求。") }
        guard bytes.count <= 48 << 20 else { throw Failure(code: 27) }
        let header = try JSONEncoder().encode(Query(op: op, path: path, length: bytes.count)) + Data([10])
        receiving = true
        return try await withCheckedThrowingContinuation { continuation in
            waiting = continuation
            write(header, bytes, to: input)
        }
    }

    // Input and data use separate USB functions, but share one pipe into
    // the supervisor. Serialize each entire request, including file bytes.
    private func write(_ header: Data, _ bytes: Data, to input: FileHandle) {
        writer.async {
            do {
                try input.write(contentsOf: header)
                if !bytes.isEmpty { try input.write(contentsOf: bytes) }
            } catch {
                Task { @MainActor in self.writeFailed(input) }
            }
        }
    }

    func allowControl(_ enabled: Bool) {
        guard enabled != controlling, ready else { return }
        controlling = enabled
        sendTouch(TouchReport(enabled ? .on : .off))
    }

    func sendTouch(_ report: TouchReport) {
        guard ready && (controlling || report.phase == .off) else { return }
        touches.append(report)
        if touches.pending.count > 12 {
            allowControl(false)
            error = "输入响应过慢，已停止操控。"
            return
        }
        flushTouch()
    }

    private func flushTouch() {
        guard !touchPending, let input, let report = touches.take() else { return }
        do {
            let header = try JSONEncoder().encode(report) + Data([10])
            touchPending = true
            write(header, Data(), to: input)
        } catch {
            writeFailed(input)
        }
    }

    private func writeFailed(_ handle: FileHandle) {
        guard input === handle else { return }
        disconnect()
        terminal = resident
        status = resident ? "常驻连接中断，请核对手机上最后一次操作。" : "数据写入失败，请保持 USB 连接，等待手机返回。"
    }

    func saveScreen(copy: Bool = false) async {
        guard activity.isEmpty else { return }
        allowControl(false)
        activity = "正在截屏…"
        defer { activity = "" }
        do {
            while receiving { try await Task.sleep(for: .milliseconds(20)) }
            try Task.checkCancellation()
            let (_, pixels) = try await request("screen")
            let png = try Media.png(pixels)
            if copy {
                NSPasteboard.general.clearContents()
                guard NSPasteboard.general.setData(png, forType: .png) else { throw Failure("无法写入剪贴板。") }
            } else {
                let panel = NSSavePanel()
                panel.allowedContentTypes = [.png]
                let stamp = Date.now.ISO8601Format().replacingOccurrences(of: ":", with: "-")
                panel.nameFieldStringValue = "Harmattan \(stamp).png"
                guard panel.runModal() == .OK, let url = panel.url else { return }
                try png.write(to: url, options: .atomic)
                screenshot = url
            }
        } catch { self.error = error.localizedDescription }
    }
}
