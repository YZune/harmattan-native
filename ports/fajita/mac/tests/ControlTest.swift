// SPDX-License-Identifier: GPL-2.0-only
import Foundation

@main
struct ControlTest {
    static func main() {
        let size = CGSize(width: 360, height: 780)
        let center = CGPoint(x: 180, y: 390)
        var input = PanelInput()
        precondition(input.press(center, size: size) == [TouchReport(.down, [540, 1170])])
        precondition(input.scroll(center, size: size, delta: CGPoint(x: 2, y: 3), wheel: false).isEmpty)
        precondition(input.drag(CGPoint(x: -3, y: 905), size: size) == [TouchReport(.move, [0, 2339])])
        precondition(input.finish() == [TouchReport(.up)])
        precondition(input.drag(center, size: size).isEmpty)
        precondition(input.scroll(center, size: size, delta: .zero, wheel: false).isEmpty)
        precondition(input.scroll(center, size: size, delta: CGPoint(x: 25, y: -13), wheel: false) ==
            [TouchReport(.down, [540, 1170]), TouchReport(.move, [615, 1131])])
        precondition(input.scroll(center, size: size, delta: CGPoint(x: 500, y: 0), wheel: false) ==
            [TouchReport(.move, [1079, 1131])])
        precondition(input.scroll(center, size: size, delta: CGPoint(x: 500, y: 0), wheel: false).isEmpty)
        precondition(input.press(.zero, size: size) == [TouchReport(.up), TouchReport(.down, [0, 0])])
        precondition(input.finish() == [TouchReport(.up)])
        for delta in [-0.12, 0.12] {
            let pair = input.magnify(.zero, size: size, delta: delta)
            precondition(pair.count == 2 && pair[0].phase == .down && pair[1].phase == .move)
            let a = pair[0].points, b = pair[1].points
            precondition(a.count == 4 && b.count == 4 && a[1] < 2131 && a[3] >= 209)
            precondition((a[0]-a[2] > b[0]-b[2]) == (delta < 0))
            precondition(input.finish() == [TouchReport(.up)])
        }
        var q = TouchQueue()
        for p in [TouchReport(.down), TouchReport(.move, [1, 2]), TouchReport(.hold),
                  TouchReport(.move, [3, 4]), TouchReport(.move, [5, 6]), TouchReport(.up), TouchReport(.down)] {
            q.append(p)
        }
        precondition(q.take()?.phase == .down && q.take()?.points == [1, 2])
        precondition(q.take()?.points == [5, 6] && q.take()?.phase == .up)
        q.append(TouchReport(.off))
        precondition(q.take()?.phase == .off && q.take() == nil)
        print("Panel coordinates, gesture lifetimes and input coalescing passed")
    }
}
