import AppKit
import SwiftUI

@main
struct JarvisApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    @ObservedObject private var state = AppState.shared

    var body: some Scene {
        MenuBarExtra {
            MenuContent().environmentObject(AppState.shared)
        } label: {
            Image(systemName: state.busy ? "ellipsis.circle" : "sparkles")
        }
        .menuBarExtraStyle(.menu)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var hotKey: HotKey?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let state = AppState.shared
        state.start()
        let spec = state.settings.hotkey
        hotKey = HotKey(spec: spec) { PanelController.shared.toggle() }
        if hotKey == nil {
            state.note("Couldn't register the hotkey \(spec). Change \"hotkey\" in config.json; the menu still works.")
        }
        // Show the panel once at launch so it's obvious where Jarvis is; Esc hides it.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { PanelController.shared.show() }
    }

    func applicationWillTerminate(_ notification: Notification) {
        AppState.shared.bridge.stop()
    }
}

struct MenuContent: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        Button("Ask Jarvis…   \(state.hotkeyLabel)") { PanelController.shared.show() }
        Divider()
        Text("This month: \(state.monthText) (estimate)")
        Text("Model: \(state.defaultModel) · start with ! for \(state.strongModel)")
        if !state.keyOK {
            Text("⚠︎ No Claude API key in Keychain (see README)")
        }
        Divider()
        Toggle("Always use \(state.strongModel)", isOn: $state.alwaysStrong)
        Toggle("Speak replies", isOn: $state.speakReplies)
        Button("New conversation") { state.newConversation() }
        Button("Open usage log") { state.openUsageLog() }
        Button("Restart brain") { state.bridge.restart() }
        Divider()
        Button("Quit Jarvis") { NSApp.terminate(nil) }
            .keyboardShortcut("q")
    }
}
