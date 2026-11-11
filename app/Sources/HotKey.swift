import Carbon
import Foundation

/// A global hotkey via Carbon's RegisterEventHotKey (needs no Accessibility permission).
final class HotKey {
    private var ref: EventHotKeyRef?
    private var handlerRef: EventHandlerRef?
    private static var action: (() -> Void)?

    let label: String

    init?(spec: String, action: @escaping () -> Void) {
        guard let parsed = HotKey.parse(spec) else { return nil }
        label = parsed.label
        HotKey.action = action
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let installed = InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
            DispatchQueue.main.async { HotKey.action?() }
            return noErr
        }, 1, &type, nil, &handlerRef)
        guard installed == noErr else { return nil }
        let id = EventHotKeyID(signature: OSType(0x4A52_5653), id: 1)   // 'JRVS'
        let status = RegisterEventHotKey(parsed.code, parsed.mods, id, GetApplicationEventTarget(), 0, &ref)
        guard status == noErr else { return nil }
    }

    deinit {
        if let ref { UnregisterEventHotKey(ref) }
        if let handlerRef { RemoveEventHandler(handlerRef) }
    }

    static func parse(_ spec: String) -> (code: UInt32, mods: UInt32, label: String)? {
        var mods: UInt32 = 0
        var label = ""
        var code: UInt32?
        for raw in spec.lowercased().split(separator: "+").map({ $0.trimmingCharacters(in: .whitespaces) }) {
            switch raw {
            case "ctrl", "control": mods |= UInt32(controlKey); label += "⌃"
            case "option", "opt", "alt": mods |= UInt32(optionKey); label += "⌥"
            case "shift": mods |= UInt32(shiftKey); label += "⇧"
            case "cmd", "command": mods |= UInt32(cmdKey); label += "⌘"
            case "space": code = UInt32(kVK_Space); label += "Space"
            default:
                guard let c = keyCodes[raw] else { return nil }
                code = UInt32(c); label += raw.uppercased()
            }
        }
        guard let code, mods != 0 else { return nil }
        return (code, mods, label)
    }

    static func label(for spec: String) -> String { parse(spec)?.label ?? spec }

    private static let keyCodes: [String: Int] = [
        "a": kVK_ANSI_A, "b": kVK_ANSI_B, "c": kVK_ANSI_C, "d": kVK_ANSI_D, "e": kVK_ANSI_E, "f": kVK_ANSI_F,
        "g": kVK_ANSI_G, "h": kVK_ANSI_H, "i": kVK_ANSI_I, "j": kVK_ANSI_J, "k": kVK_ANSI_K, "l": kVK_ANSI_L,
        "m": kVK_ANSI_M, "n": kVK_ANSI_N, "o": kVK_ANSI_O, "p": kVK_ANSI_P, "q": kVK_ANSI_Q, "r": kVK_ANSI_R,
        "s": kVK_ANSI_S, "t": kVK_ANSI_T, "u": kVK_ANSI_U, "v": kVK_ANSI_V, "w": kVK_ANSI_W, "x": kVK_ANSI_X,
        "y": kVK_ANSI_Y, "z": kVK_ANSI_Z, "0": kVK_ANSI_0, "1": kVK_ANSI_1, "2": kVK_ANSI_2, "3": kVK_ANSI_3,
        "4": kVK_ANSI_4, "5": kVK_ANSI_5, "6": kVK_ANSI_6, "7": kVK_ANSI_7, "8": kVK_ANSI_8, "9": kVK_ANSI_9,
        "/": kVK_ANSI_Slash, ".": kVK_ANSI_Period, ";": kVK_ANSI_Semicolon, "'": kVK_ANSI_Quote,
    ]
}
