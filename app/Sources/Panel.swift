import AppKit
import SwiftUI

extension Notification.Name {
    static let jarvisFocus = Notification.Name("jarvisFocus")
}

/// A floating Spotlight-style panel that can take keyboard focus without a Dock icon.
final class FloatingPanel: NSPanel {
    init(content: NSView) {
        super.init(contentRect: NSRect(x: 0, y: 0, width: PanelController.size.width, height: PanelController.size.height),
                   styleMask: [.borderless, .nonactivatingPanel, .fullSizeContentView],
                   backing: .buffered, defer: false)
        isFloatingPanel = true
        level = .floating
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        isMovableByWindowBackground = true
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        contentView = content
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }
    override func cancelOperation(_ sender: Any?) { PanelController.shared.hide() }
}

final class PanelController {
    static let shared = PanelController()
    static let size = NSSize(width: 520, height: 500)

    private lazy var panel: FloatingPanel = {
        let host = NSHostingView(rootView: PromptView().environmentObject(AppState.shared))
        host.frame = NSRect(origin: .zero, size: PanelController.size)
        return FloatingPanel(content: host)
    }()
    private var placed = false

    var isVisible: Bool { panel.isVisible }

    func toggle() {
        if panel.isVisible && panel.isKeyWindow { hide() } else { show() }
    }

    func show() {
        if !placed, let screen = NSScreen.main {
            let f = screen.visibleFrame
            panel.setFrameOrigin(NSPoint(x: f.midX - PanelController.size.width / 2,
                                         y: f.maxY - PanelController.size.height - f.height * 0.10))
            placed = true
        }
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
        NotificationCenter.default.post(name: .jarvisFocus, object: nil)
    }

    func hide() {
        panel.orderOut(nil)
    }
}

struct VisualEffect: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = .hudWindow
        v.blendingMode = .behindWindow
        v.state = .active
        return v
    }
    func updateNSView(_ v: NSVisualEffectView, context: Context) {}
}
