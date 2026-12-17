// SPDX-License-Identifier: GPL-2.0-only
import SwiftUI

@main
struct HarmattanCompanion: App {
    @State private var device = Connection()

    var body: some Scene {
        Window("Harmattan 助手", id: "main") {
            Workspace(device: device)
                .frame(minWidth: 740, minHeight: 530)
                .task { await device.monitor() }
                .onDisappear { device.detach() }
        }
        .defaultSize(width: 910, height: 640)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .toolbar) {
                Button("存储手机截屏…") { Task { await device.saveScreen() } }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
                    .disabled(!device.ready || !device.activity.isEmpty)
            }
        }
    }
}

private struct Workspace: View {
    @Bindable var device: Connection
    @State private var section: SectionID? = .files

    var body: some View {
        Group {
            if device.ready {
                NavigationSplitView {
                    VStack(alignment: .leading, spacing: 0) {
                        HStack(spacing: 10) {
                            Image(systemName: "iphone").font(.title)
                            VStack(alignment: .leading, spacing: 4) {
                                Text("OnePlus 6T").font(.headline)
                                Label(device.resident ? "常驻桌面已连接" : "临时桌面已连接", systemImage: "circle.fill")
                                    .font(.caption).foregroundStyle(.green)
                            }
                        }.padding(18)
                        List(SectionID.allCases, selection: $section) { pane in
                            Label(pane.rawValue, systemImage: pane.symbol).tag(pane)
                        }
                        .disabled(!device.activity.isEmpty)
                        Spacer()
                        VStack(alignment: .leading, spacing: 7) {
                            if let free = device.free {
                                Text("可用空间 " + ByteCountFormatter.string(fromByteCount: Int64(free), countStyle: .file))
                            }
                            if let end = device.remainingUntil {
                                TimelineView(.periodic(from: .now, by: 1)) { t in
                                    let n = max(Int(end.timeIntervalSince(t.date)), 0)
                                    Text(String(format: "约剩 %02d:%02d", n/60, n%60)).monospacedDigit()
                                }
                            }
                            Text(device.persistent ? "MyDocs 文件重启后保留" :
                                 device.resident ? "重启手机后文件将清空" : "结束后手机文件将清空")
                                .fixedSize(horizontal: false, vertical: true)
                            if device.resident {
                                Button("断开连接", systemImage: "eject") { device.detach() }
                                    .disabled(!device.activity.isEmpty)
                                    .help("断开助手，保留当前手机桌面和文件")
                            }
                        }
                        .font(.caption).foregroundStyle(.secondary).padding(18)
                    }
                    .navigationSplitViewColumnWidth(min: 172, ideal: 190, max: 245)
                } detail: {
                    let pane = section ?? .files
                    Group {
                        if pane == .screen {
                            Screen(device: device)
                        } else {
                            Library(device: device, section: pane).id(pane)
                        }
                    }
                    .navigationTitle(pane.rawValue)
                    .toolbar {
                        if pane != .screen {
                            Button { Task { await device.saveScreen() } } label: {
                                Label("截屏", systemImage: "camera")
                            }.help("截取手机全屏并存为 PNG").disabled(device.busy)
                        }
                    }
                }
            } else {
                Welcome(device: device)
                    .onAppear { section = .files }
            }
        }
        .alert("操作未完成", isPresented: Binding(get: { device.error != nil },
               set: { if !$0 { device.error = nil } })) {
            Button("好") { device.error = nil }
        } message: { Text(device.error ?? "") }
    }
}

private struct Welcome: View {
    let device: Connection

    private var message: String {
        guard let config = device.config else { return "缺少配对配置，请重新构建助手。" }
        if !device.status.isEmpty { return device.status }
        return config.resident == nil ? "请用 USB 连接已配对的一加 6T，进入 fastboot 模式。" :
            "支持助手的常驻版开机后，接入 USB 即可自动连接。\n旧版系统请进入 fastboot，启动临时桌面。"
    }

    var body: some View {
        VStack(spacing: 0) {
            Spacer()
            ZStack {
                RadialGradient(colors: [.cyan.opacity(0.16), .clear], center: .center,
                               startRadius: 0, endRadius: 108)
                ZStack {
                    RoundedRectangle(cornerRadius: 22, style: .continuous)
                        .fill(LinearGradient(colors: [.cyan, .blue, .indigo],
                                             startPoint: .topLeading, endPoint: .bottomTrailing))
                    Circle().stroke(.white.opacity(0.23), lineWidth: 24).frame(width: 130).offset(x: 32, y: 32)
                    Circle().stroke(.white.opacity(0.20), lineWidth: 15).frame(width: 104).offset(x: -42, y: -48)
                    Image(systemName: "arrow.left.arrow.right").font(.system(size: 32, weight: .medium))
                        .foregroundStyle(.white)
                }
                .frame(width: 90, height: 172)
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous)
                    .stroke(Color(white: 0.13), lineWidth: 5))
                .overlay(alignment: .top) { Capsule().fill(Color(white: 0.13)).frame(width: 30, height: 6).padding(.top, 5) }
                .rotationEffect(.degrees(-8)).shadow(color: .blue.opacity(0.24), radius: 15, y: 12)
                badge("folder.fill", .blue).offset(x: -76, y: 37)
                badge("photo.fill", .orange).offset(x: 69, y: -38)
                badge("music.note", .pink).offset(x: 85, y: 40)
            }
            .frame(width: 360, height: 216).accessibilityHidden(true)
            Text("Harmattan 助手").font(.system(size: 31, weight: .semibold)).padding(.top, 6)
            Text("文件管理   ·   照片与音乐导入   ·   投屏与截屏")
                .foregroundStyle(.secondary).padding(.top, 9)
            Text(message)
                .multilineTextAlignment(.center).frame(maxWidth: 530, minHeight: 38).padding(.top, 16)
            if device.active {
                ProgressView().controlSize(.regular).frame(height: 42)
            } else {
                HStack(spacing: 12) {
                    if device.config?.resident != nil {
                        Button("连接常驻桌面", systemImage: "cable.connector") { device.start(attach: true) }
                            .buttonStyle(.borderedProminent)
                    }
                    Button("启动临时桌面", systemImage: "play.fill") { device.start() }
                }.controlSize(.large).frame(height: 42)
                    .disabled(device.config == nil || device.busy)
            }
            Spacer()
            if let config = device.config {
                HStack {
                    Label("OnePlus 6T   ·   临时桌面 \(config.seconds / 60) 分钟   ·   临时桌面文件重启后清空",
                          systemImage: "info.circle")
                    Spacer()
                    Button("会话记录") { NSWorkspace.shared.open(URL(filePath: config.sessions)) }
                        .buttonStyle(.link)
                }
                .font(.callout).foregroundStyle(.secondary).padding(20)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(.background)
    }

    private func badge(_ icon: String, _ color: Color) -> some View {
        Image(systemName: icon).font(.system(size: 24, weight: .medium)).foregroundStyle(color.gradient)
            .frame(width: 50, height: 50).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(.white.opacity(0.45)))
            .shadow(color: .black.opacity(0.13), radius: 7, y: 4)
    }
}

private struct Screen: View {
    let device: Connection
    @State private var frame: CGImage?
    @State private var playing = true
    @State private var rate = ""
    @State private var copied = false
    @Environment(\.scenePhase) private var phase

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                Color.black.opacity(0.94)
                if let frame {
                    Image(decorative: frame, scale: 1).resizable().aspectRatio(contentMode: .fit)
                        .accessibilityLabel("手机实时画面")
                        .overlay {
                            if device.controlling && playing && phase == .active && device.activity.isEmpty {
                                ControlSurface(send: device.sendTouch)
                            }
                        }
                } else if playing {
                    ProgressView().colorScheme(.dark)
                }
                VStack {
                    HStack {
                        Label(playing ? "投屏中" : "已暂停", systemImage: playing ? "record.circle" : "pause.circle")
                            .foregroundStyle(playing ? .mint : .white)
                        Spacer()
                        Text(rate).monospacedDigit().foregroundStyle(.white.opacity(0.72))
                    }.font(.caption).padding(16).allowsHitTesting(false)
                    Spacer()
                }
            }
            HStack(spacing: 12) {
                Button { playing.toggle() } label: {
                    Label(playing ? "暂停" : "继续", systemImage: playing ? "pause.fill" : "play.fill")
                }.keyboardShortcut(.space, modifiers: [])
                Toggle("允许操控", isOn: Binding(get: { device.controlling }, set: device.allowControl))
                    .toggleStyle(.switch)
                    .disabled(!playing || frame == nil || phase != .active)
                    .help("单击、长按、拖动或从边缘滑入。滚轮和双指滚动可滑动画面，双指捏合可缩放。")
                Spacer()
                if let url = device.screenshot {
                    Button("在访达中显示") { NSWorkspace.shared.activateFileViewerSelecting([url]) }
                        .buttonStyle(.link)
                }
                Button(copied ? "已复制" : "复制截屏") {
                    Task {
                        await device.saveScreen(copy: true)
                        copied = device.error == nil
                        try? await Task.sleep(for: .seconds(2))
                        copied = false
                    }
                }.help("复制手机当前的 1080 × 2340 画面")
                Button { Task { await device.saveScreen() } } label: {
                    Label("保存截屏…", systemImage: "camera")
                }.buttonStyle(.borderedProminent)
                    .help("将手机当前的 1080 × 2340 画面保存为 PNG")
            }
            .padding(16).disabled(!device.activity.isEmpty)
        }
        .onDisappear { device.allowControl(false) }
        .onChange(of: playing && phase == .active && device.activity.isEmpty) { _, enabled in
            if !enabled { device.allowControl(false) }
        }
        .task(id: playing && phase != .background) {
            guard playing && phase != .background else { rate = ""; return }
            var since = ContinuousClock.now
            var count = 0
            var first = true
            rate = ""
            do {
                while device.ready && !Task.isCancelled {
                    if device.busy {
                        try await Task.sleep(for: .milliseconds(25))
                        continue
                    }
                    let (_, data) = try await device.request(first ? "preview" : "next")
                    try Task.checkCancellation()
                    if !data.isEmpty {
                        frame = try Media.image(data)
                        first = false
                        count += 1
                    }
                    let now = ContinuousClock.now
                    let elapsed = now - since
                    if elapsed >= .seconds(1) {
                        rate = count == 0 ? "画面静止" :
                            String(format: "%.1f fps", Double(count) / (elapsed / .seconds(1)))
                        count = 0
                        since = now
                    }
                }
            } catch is CancellationError {
            } catch {
                playing = false
                if device.ready { device.error = error.localizedDescription }
            }
        }
    }
}
