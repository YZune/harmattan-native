// SPDX-License-Identifier: GPL-2.0-only
import SwiftUI
import AppKit

// Coordinates are in a flipped view exactly covering the aspect-fit image.
// Preserve the panel's top and bottom margins for the original Swipe windows.
struct PanelInput {
    enum Source { case mouse, trackpad, wheel, pinch }

    private(set) var source: Source?
    private var position = CGPoint.zero
    private var anchor = CGPoint.zero
    private var scale: CGFloat = 0
    private var last = [Int]()

    private func coordinates(_ point: CGPoint, size: CGSize) -> [Int] {
        let x = min(1079, max(0, point.x * 1080 / size.width))
        let y = min(2339, max(0, point.y * 2340 / size.height))
        return [Int(x), Int(y)]
    }

    mutating func finish() -> [TouchReport] {
        guard source != nil else { return [] }
        self = PanelInput()
        return [TouchReport(.up)]
    }

    mutating func press(_ point: CGPoint, size: CGSize) -> [TouchReport] {
        var output = finish()
        source = .mouse
        last = coordinates(point, size: size)
        output.append(TouchReport(.down, last))
        return output
    }

    mutating func drag(_ point: CGPoint, size: CGSize) -> [TouchReport] {
        guard source == .mouse else { return [] }
        return move(coordinates(point, size: size))
    }

    private mutating func move(_ points: [Int]) -> [TouchReport] {
        guard last != points else { return [] }
        last = points
        return [TouchReport(.move, points)]
    }

    // AppKit supplies natural scrolling deltas. End with the fingers and
    // let the original application supply its own inertia.
    mutating func scroll(_ point: CGPoint, size: CGSize, delta: CGPoint, wheel: Bool) -> [TouchReport] {
        guard source != .mouse, source != .pinch, delta != .zero else { return [] }
        let kind: Source = wheel ? .wheel : .trackpad
        var output = [TouchReport]()
        if source != kind {
            output = finish()
            position = point
        }
        let top = size.height * 209 / 2340
        let margin = min(top + 1, size.height/2)
        let next = CGPoint(x: min(size.width, max(0, position.x + delta.x)),
                           y: min(size.height - margin, max(margin, position.y + delta.y)))
        let points = coordinates(next, size: size)
        if source == nil {
            let start = coordinates(point, size: size)
            guard start != points else { return output }
            source = kind
            last = start
            output.append(TouchReport(.down, last))
        }
        position = next
        output += move(points)
        return output
    }

    // Use two stable slots. Shift the midpoint just enough to keep both
    // contacts inside the visible content throughout a pinch.
    private func pair(_ amount: CGFloat) -> [Int] {
        let dx = amount * 285, dy = amount * 675
        return [Int(anchor.x + dx), Int(anchor.y + dy), Int(anchor.x - dx), Int(anchor.y - dy)]
    }

    mutating func magnify(_ point: CGPoint, size: CGSize, delta: CGFloat) -> [TouchReport] {
        guard source != .mouse, delta.isFinite, delta != 0 else { return [] }
        var output = [TouchReport]()
        if source != .pinch {
            output = finish()
            source = .pinch
            let location = coordinates(point, size: size)
            anchor = CGPoint(x: min(793, max(286, location[0])), y: min(1454, max(885, location[1])))
            scale = delta < 0 ? 1 : 0.16
            last = pair(scale)
            output.append(TouchReport(.down, last))
        }
        scale = min(1, max(0.08, scale + 1.8 * delta))
        output += move(pair(scale))
        return output
    }
}

struct ControlSurface: NSViewRepresentable {
    let send: (TouchReport) -> Void

    func makeNSView(context: Context) -> PanelView {
        let view = PanelView()
        view.send = send
        return view
    }

    func updateNSView(_ view: PanelView, context: Context) {
        view.send = send
    }

    static func dismantleNSView(_ view: PanelView, coordinator: ()) {
        view.releaseContact()
        view.send = nil
    }
}

@MainActor
final class PanelView: NSView {
    var send: ((TouchReport) -> Void)?
    private var mapping = PanelInput()
    private var tracking: PanelInput.Source?
    private var hold: Task<Void, Never>?
    private var endWheel: Task<Void, Never>?
    override var isFlipped: Bool { true }

    override func viewWillMove(toWindow newWindow: NSWindow?) {
        releaseContact()
        if let window {
            NotificationCenter.default.removeObserver(self, name: NSWindow.didResignKeyNotification, object: window)
        }
        if let newWindow {
            NotificationCenter.default.addObserver(self, selector: #selector(resigned(_:)),
                name: NSWindow.didResignKeyNotification, object: newWindow)
        }
        super.viewWillMove(toWindow: newWindow)
    }

    override func setFrameSize(_ newSize: NSSize) {
        if newSize != bounds.size { releaseContact() }
        super.setFrameSize(newSize)
    }

    private func location(_ event: NSEvent) -> CGPoint? {
        guard let window, window.isKeyWindow, event.window === window,
              bounds.width > 0, bounds.height > 0 else { return nil }
        let p = convert(event.locationInWindow, from: nil)
        guard p.x.isFinite, p.y.isFinite else { return nil }
        return p
    }

    private func deliver(_ reports: [TouchReport]) {
        for report in reports {
            send?(report)
            switch report.phase {
            case .down:
                hold = Task { [weak self] in
                    while !Task.isCancelled {
                        do { try await Task.sleep(for: .milliseconds(125)) } catch { return }
                        self?.send?(TouchReport(.hold))
                    }
                }
            case .up:
                hold?.cancel()
                hold = nil
                endWheel?.cancel()
                endWheel = nil
            default: break
            }
        }
    }

    @objc private func resigned(_ note: Notification) { releaseContact() }

    func releaseContact() {
        tracking = nil
        deliver(mapping.finish())
    }
    override func cancelOperation(_ sender: Any?) { releaseContact() }

    override func mouseDown(with event: NSEvent) {
        guard let p = location(event), bounds.contains(p) else { return }
        tracking = nil
        deliver(mapping.press(p, size: bounds.size))
    }

    override func mouseDragged(with event: NSEvent) {
        guard let p = location(event) else { releaseContact(); return }
        deliver(mapping.drag(p, size: bounds.size))
    }

    override func mouseUp(with event: NSEvent) {
        guard mapping.source == .mouse else { return }
        mouseDragged(with: event)
        releaseContact()
    }

    override func scrollWheel(with event: NSEvent) {
        guard mapping.source != .mouse, tracking != .pinch else { return }
        if !event.momentumPhase.isEmpty || event.phase.contains(.cancelled) {
            releaseContact()
            return
        }
        let wheel = event.phase.isEmpty
        if event.phase.contains(.began) || event.phase.contains(.mayBegin) {
            releaseContact()
            tracking = .trackpad
        }
        guard let p = location(event), bounds.contains(p), wheel || tracking == .trackpad else {
            releaseContact()
            return
        }
        if event.phase.contains(.mayBegin) { return }
        let factor: CGFloat = event.hasPreciseScrollingDeltas ? 1 : 32
        let delta = CGPoint(x: event.scrollingDeltaX * factor, y: event.scrollingDeltaY * factor)
        guard delta.x.isFinite, delta.y.isFinite else { releaseContact(); return }
        deliver(mapping.scroll(p, size: bounds.size, delta: delta, wheel: wheel))
        if event.phase.contains(.ended) { releaseContact() }
        if mapping.source == .wheel {
            endWheel?.cancel()
            endWheel = Task { [weak self] in
                do { try await Task.sleep(for: .milliseconds(110)) } catch { return }
                self?.releaseContact()
            }
        }
    }

    override func magnify(with event: NSEvent) {
        guard mapping.source != .mouse else { return }
        if event.phase.contains(.began) {
            releaseContact()
            tracking = .pinch
        }
        guard tracking == .pinch else { return }
        guard !event.phase.contains(.cancelled), let p = location(event), bounds.contains(p) else {
            releaseContact()
            return
        }
        deliver(mapping.magnify(p, size: bounds.size, delta: event.magnification))
        if event.phase.contains(.ended) { releaseContact() }
    }
}
