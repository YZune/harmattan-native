// SPDX-License-Identifier: GPL-2.0-only
import SwiftUI
import UniformTypeIdentifiers

private enum Change: Identifiable {
    case folder, rename(Item)
    var id: String {
        switch self {
        case .folder: "新建文件夹"
        case .rename: "重命名"
        }
    }
}

private struct NameSheet: View {
    let change: Change
    let save: (String) -> Void
    @State private var name = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Text(change.id).font(.headline)
            TextField("名称", text: $name)
            HStack {
                Spacer()
                Button("取消") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("确定") {
                    dismiss()
                    save(name)
                }
                .keyboardShortcut(.defaultAction)
                .disabled(name.isEmpty || name.hasPrefix(".") || name.contains("/") ||
                          name.contains("\\") || name.utf8.count > 255)
            }
        }
        .padding(22).frame(width: 340)
        .onAppear { if case let .rename(item) = change { name = item.name } }
    }
}

struct Library: View {
    let device: Connection
    let section: SectionID
    @State private var paths = [String]()
    @State private var selection: String?
    @State private var items = [Item]()
    @State private var indexed: Int?
    @State private var change: Change?
    @State private var deleting: Item?
    @State private var targeted = false
    @State private var loaded = false
    @State private var notice = ""
    @State private var mediaChange = 0

    private var folder: String { ([section.root] + paths).filter { !$0.isEmpty }.joined(separator: "/") }
    private var selected: Item? { items.first { $0.id == selection } }
    private func path(_ name: String) -> String { folder.isEmpty ? name : folder + "/" + name }
    private func fixed(_ item: Item) -> Bool { folder.isEmpty && ["Pictures", "Music"].contains(item.name) }

    private var hint: String {
        switch section {
        case .photos: "JPEG 原样导入，HEIC、PNG 等转为 JPEG"
        case .tracks: device.config?.lame == nil ? "支持本地 MP3" : "MP3 原样导入，M4A、WAV 等转为 MP3"
        default: "拖入文件上传，双击文件可保存到 Mac"
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Button { navigate(up: true) } label: { Image(systemName: "chevron.left") }
                    .help("上一级").disabled(paths.isEmpty)
                Text(folder.isEmpty ? "MyDocs" : "MyDocs / " + folder.replacingOccurrences(of: "/", with: " / "))
                    .lineLimit(1).truncationMode(.middle).font(.headline)
                Spacer()
                Button { Task { await reload() } } label: { Image(systemName: "arrow.clockwise") }
                    .help("刷新").keyboardShortcut("r")
                Button { change = .folder } label: { Image(systemName: "folder.badge.plus") }
                    .help("新建文件夹").keyboardShortcut("n", modifiers: [.command, .shift])
                Button { choose() } label: { Label(section.action, systemImage: "arrow.up.doc") }
                    .buttonStyle(.borderedProminent).keyboardShortcut("o")
            }
            .padding(.horizontal, 18).padding(.vertical, 12)
            Divider()
            table
            Divider()
            HStack {
                if let item = selected {
                    if item.folder {
                        Button("打开") { navigate(into: item.name) }
                    } else {
                        Button("存到 Mac…") { download(item) }
                    }
                    Button("重命名") { change = .rename(item) }.disabled(fixed(item))
                    Button("删除", role: .destructive) { deleting = item }.disabled(fixed(item))
                } else {
                    Text("\(items.count) 项")
                    if let indexed {
                        Text("·  媒体库已收录 \(indexed) \(section == .photos ? "张照片" : "首歌曲")")
                    }
                }
                Spacer()
                Text(device.activity.isEmpty ? notice : device.activity)
                    .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
            .padding(.horizontal, 18).frame(height: 44)
        }
        .overlay {
            if targeted {
                RoundedRectangle(cornerRadius: 14).stroke(Color.accentColor, lineWidth: 3)
                    .background(.tint.opacity(0.07)).padding(5).allowsHitTesting(false)
            }
        }
        .disabled(device.busy)
        .dropDestination(for: URL.self) { urls, _ in
            guard !device.busy, !urls.isEmpty, urls.allSatisfy(\.isFileURL) else { return false }
            upload(urls)
            return true
        } isTargeted: { targeted = $0 }
        .task { await reload() }
        .task(id: mediaChange) {
            // Tracker discovers files asynchronously. Only refresh its count,
            // never repeat the transfer or replace the user's selection.
            guard mediaChange > 0, !section.root.isEmpty else { return }
            for seconds in [2, 4, 8] {
                do { try await Task.sleep(for: .seconds(seconds)) } catch { return }
                guard device.ready else { return }
                if !device.busy {
                    indexed = try? await device.request(section == .photos ? "photos" : "tracks").0.count
                }
            }
        }
        .sheet(item: $change) { edit in
            NameSheet(change: edit) { name in
                switch edit {
                case .folder: mutate("mkdir", name)
                case .rename(let item): if name != item.name { mutate("rename", item.name, extra: Data(name.utf8)) }
                }
            }
        }
        .alert("从手机删除所选项目？", isPresented: Binding(get: { deleting != nil },
              set: { if !$0 { deleting = nil } }), presenting: deleting) { item in
            Button("删除", role: .destructive) { mutate("delete", item.name) }
            Button("取消", role: .cancel) {}
        } message: { item in Text("“\(item.name)”将从手机中删除，此操作无法撤销。") }
    }

    private var table: some View {
        Table(items, selection: $selection) {
            TableColumn("名称") { item in
                Label {
                    Text(item.name).lineLimit(1).truncationMode(.middle)
                } icon: {
                    Image(systemName: item.folder ? "folder.fill" : section == .files ? "doc" : section.symbol)
                        .foregroundStyle(item.folder ? .cyan : section == .tracks ? .pink : .blue)
                }
            }
            TableColumn("大小") { item in
                Text(item.folder ? "—" : ByteCountFormatter.string(fromByteCount: item.size, countStyle: .file))
                    .foregroundStyle(.secondary).monospacedDigit()
            }.width(100)
        }
        .contextMenu(forSelectionType: String.self) { ids in
            if let item = items.first(where: { ids.contains($0.id) }) {
                Button(item.folder ? "打开" : "存到 Mac…") { open(item) }
                if !fixed(item) {
                    Button("重命名…") { change = .rename(item) }
                    Button("删除…", role: .destructive) { deleting = item }
                }
            }
        } primaryAction: { ids in
            if let item = items.first(where: { ids.contains($0.id) }) { open(item) }
        }
        .overlay {
            if loaded && items.isEmpty {
                ContentUnavailableView("拖入文件或选择“\(section.action)”", systemImage: section.symbol,
                                       description: Text(hint)).allowsHitTesting(false)
            }
        }
    }

    private func navigate(into name: String = "", up: Bool = false) {
        if up { paths.removeLast() } else { paths.append(name) }
        items = []
        loaded = false
        selection = nil
        Task { await reload() }
    }

    private func open(_ item: Item) {
        if item.folder { navigate(into: item.name) } else { download(item) }
    }

    private func reload(_ message: String = "") async {
        device.activity = "正在读取…"
        defer { device.activity = "" }
        do {
            while device.receiving { try await Task.sleep(for: .milliseconds(20)) }
            try Task.checkCancellation()
            let (result, _) = try await device.request("list", path: folder)
            items = (result.items ?? []).sorted {
                if $0.folder != $1.folder { return $0.folder }
                return $0.name.localizedStandardCompare($1.name) == .orderedAscending
            }
            if selected == nil { selection = nil }
            loaded = true
            notice = message
            if section == .photos || section == .tracks {
                indexed = try? await device.request(section == .photos ? "photos" : "tracks").0.count
            }
        } catch { device.error = error.localizedDescription }
    }

    private func mutate(_ op: String, _ name: String, extra: Data = Data()) {
        Task {
            do {
                _ = try await device.request(op, path: path(name), bytes: extra)
                await reload()
                mediaChange += 1
            } catch { device.error = error.localizedDescription }
        }
    }

    private func download(_ item: Item) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = item.name
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task {
            device.activity = "正在下载…"
            defer { device.activity = "" }
            do {
                let (_, bytes) = try await device.request("get", path: path(item.name))
                try bytes.write(to: url, options: .atomic)
                notice = "已保存到 \(url.lastPathComponent)"
            } catch { device.error = error.localizedDescription }
        }
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.prompt = section.action
        panel.message = hint
        if section == .photos { panel.allowedContentTypes = [.image] }
        if section == .tracks { panel.allowedContentTypes = device.config?.lame == nil ? [.mp3] : [.audio] }
        if panel.runModal() == .OK { upload(panel.urls) }
    }

    private func upload(_ urls: [URL]) {
        Task {
            var done = 0
            let python = device.config?.python, destination = section
            for url in urls {
                device.activity = "\(done + 1) / \(urls.count) · \(url.lastPathComponent)"
                do {
                    let (name, bytes) = try await Task.detached(priority: .userInitiated) {
                        try Media.prepare(url, for: destination, python: python)
                    }.value
                    _ = try await device.request("put", path: path(name.precomposedStringWithCanonicalMapping), bytes: bytes)
                    done += 1
                } catch {
                    device.error = "\(url.lastPathComponent) · \(error.localizedDescription)\n已完成 \(done) 项，剩余项目未传输。"
                    break
                }
            }
            if device.ready {
                await reload("已传输 \(done) 项")
                mediaChange += 1
            }
            else { device.activity = "" }
        }
    }
}
