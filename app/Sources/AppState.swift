import AppKit
import Foundation
import SwiftUI

struct ChatItem: Identifiable {
    enum Kind { case user, jarvis, error, note, card }
    let id = UUID()
    let kind: Kind
    let text: String
    var meta = ""
    var card: ConfirmCard?
}

/// One pending text or call. The message text is fixed: what's shown is exactly what gets sent.
final class ConfirmCard: ObservableObject, Identifiable {
    enum Kind { case text, call }
    enum Phase: Equatable { case resolving, ready, working, done(String) }

    let id = UUID()
    let actionID: String
    let kind: Kind
    let to: String
    let message: String
    @Published var phase: Phase = .resolving
    @Published var candidates: [ContactHandle] = []
    @Published var selected = 0
    @Published var manual = ""
    @Published var problem: String?

    init(actionID: String, kind: Kind, to: String, message: String) {
        self.actionID = actionID
        self.kind = kind
        self.to = to
        self.message = message
    }

    var chosen: ContactHandle? {
        if candidates.indices.contains(selected) { return candidates[selected] }
        let m = manual.trimmingCharacters(in: .whitespaces)
        return ContactsLookup.looksLikeHandle(m) ? ContactHandle(name: m, value: m, label: "") : nil
    }
}

final class AppState: ObservableObject {
    static let shared = AppState()

    let settings = Settings.load()
    lazy var bridge = AgentBridge(repo: settings.repoPath) { [weak self] e in self?.handle(e) }
    let speaker = Speaker()
    let listener = Listener()

    @Published var items: [ChatItem] = []
    @Published var busy = false
    @Published var status = ""
    @Published var monthUSD: Double = 0
    @Published var keyOK = true
    @Published var defaultModel = "Haiku 5.5"
    @Published var strongModel = "Sonnet 5.5"
    @Published var lastMeta = ""
    @Published var alwaysStrong: Bool = UserDefaults.standard.bool(forKey: "alwaysStrong") {
        didSet { UserDefaults.standard.set(alwaysStrong, forKey: "alwaysStrong") }
    }
    @Published var speakReplies: Bool {
        didSet {
            UserDefaults.standard.set(speakReplies, forKey: "speakReplies")
            if !speakReplies { speaker.stop() }
        }
    }

    private var currentAsk: String?
    private var cards: [String: ConfirmCard] = [:]

    private init() {
        let d = UserDefaults.standard
        speakReplies = d.object(forKey: "speakReplies") == nil ? Settings.load().speakRepliesDefault
                                                                : d.bool(forKey: "speakReplies")
    }

    var hotkeyLabel: String { HotKey.label(for: settings.hotkey) }
    var monthText: String { String(format: "$%.2f", monthUSD) }

    func start() {
        speaker.voiceIdentifier = settings.voice
        bridge.start()
        Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { [weak self] _ in
            self?.bridge.send(["type": "usage"])
        }
    }

    // MARK: asking
    func ask(_ raw: String) {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !busy else { return }
        speaker.stop()
        let id = String(UUID().uuidString.prefix(8))
        currentAsk = id
        items.append(ChatItem(kind: .user, text: text))
        busy = true
        status = "Thinking…"
        bridge.send(["type": "ask", "id": id, "text": text, "always_strong": alwaysStrong])
    }

    func newConversation() {
        guard !busy else { return }
        speaker.stop()
        items.removeAll()
        lastMeta = ""
        bridge.send(["type": "reset"])
    }

    func note(_ text: String) { items.append(ChatItem(kind: .note, text: text)) }

    func openUsageLog() {
        if FileManager.default.fileExists(atPath: Paths.usageLog) {
            NSWorkspace.shared.open(URL(fileURLWithPath: Paths.usageLog))
        } else {
            note("No usage yet.")
            PanelController.shared.show()
        }
    }

    // MARK: brain events
    func handle(_ e: [String: Any]) {
        let type = e["type"] as? String ?? ""
        if let m = e["month_usd"] as? Double { monthUSD = m }
        switch type {
        case "ready":
            keyOK = e["key_ok"] as? Bool ?? false
            if let models = e["models"] as? [String: Any] {
                defaultModel = models["default"] as? String ?? defaultModel
                strongModel = models["strong"] as? String ?? strongModel
            }
            for w in (e["warnings"] as? [String] ?? []) {
                items.append(ChatItem(kind: .error, text: w))
            }
            if !keyOK {
                items.append(ChatItem(kind: .error, text: "No Claude API key in Keychain yet. In Terminal run:\nsecurity add-generic-password -U -a \"$USER\" -s jarvis-anthropic-api-key -w\n(it asks for the key), then choose Restart brain from the menu."))
            }
        case "status":
            status = e["text"] as? String ?? status
        case "confirm":
            showCard(e)
        case "confirm_expired":
            if let id = e["action_id"] as? String, let card = cards[id] {
                card.phase = .done("Timed out. Nothing was sent.")
            }
        case "reply":
            let text = e["text"] as? String ?? ""
            let model = e["model_name"] as? String ?? ""
            let cost = e["cost_usd"] as? Double ?? 0
            let why = e["why"] as? String ?? ""
            let meta = "\(model) · \(String(format: "$%.4f", cost))" + (why == "default" ? "" : " · \(why)")
            items.append(ChatItem(kind: .jarvis, text: text, meta: meta))
            if let note = e["note"] as? String { self.note(note) }
            lastMeta = meta
            finishAsk()
            if speakReplies { speaker.say(text) }
        case "error":
            items.append(ChatItem(kind: .error, text: e["text"] as? String ?? "Something went wrong."))
            finishAsk()
        case "fatal":
            items.append(ChatItem(kind: .error, text: e["text"] as? String ?? "The brain stopped."))
            finishAsk()
            PanelController.shared.show()
        case "restarted":
            if busy {
                items.append(ChatItem(kind: .error, text: "The brain restarted mid-answer. Ask again."))
                finishAsk()
            }
            for c in cards.values where c.phase == .ready || c.phase == .resolving {
                c.phase = .done("The brain restarted. Nothing was sent.")
            }
        default:
            break
        }
    }

    private func finishAsk() {
        busy = false
        status = ""
        currentAsk = nil
    }

    // MARK: confirm cards (the only path to sending or calling)
    private func showCard(_ e: [String: Any]) {
        guard let actionID = e["action_id"] as? String else { return }
        let kind: ConfirmCard.Kind = (e["kind"] as? String) == "call" ? .call : .text
        let card = ConfirmCard(actionID: actionID, kind: kind, to: e["to"] as? String ?? "",
                               message: e["message"] as? String ?? "")
        cards[actionID] = card
        items.append(ChatItem(kind: .card, text: "", card: card))
        status = kind == .text ? "Waiting for you to confirm the text…" : "Waiting for you to confirm the call…"
        PanelController.shared.show()
        if speakReplies {
            speaker.say(kind == .text ? "Here's the text. Check it, then click Send." : "Click Call to call \(card.to).")
        }
        ContactsLookup.find(card.to, phonesOnly: kind == .call) { handles, problem in
            card.candidates = handles
            card.problem = problem
            card.phase = .ready
        }
    }

    func approve(_ card: ConfirmCard) {
        guard card.phase == .ready, let h = card.chosen else { return }
        card.phase = .working
        if card.kind == .text {
            DispatchQueue.global(qos: .userInitiated).async {
                let r = Actions.sendIMessage(to: h.value, text: card.message)
                DispatchQueue.main.async {
                    card.phase = .done(r.ok ? "Sent to \(h.name)." : "Not sent: \(r.detail)")
                    self.bridge.send(["type": "confirm_result", "action_id": card.actionID,
                                      "status": r.ok ? "sent" : "failed", "name": h.name,
                                      "handle": h.value, "detail": r.detail])
                }
            }
        } else {
            let ok = Actions.call(h.value)
            card.phase = .done(ok ? "Opened the call prompt for \(h.name). Tap Call there." : "Couldn't open the call prompt.")
            bridge.send(["type": "confirm_result", "action_id": card.actionID, "status": ok ? "opened" : "failed",
                         "name": h.name, "handle": h.value, "detail": ok ? "" : "couldn't open tel: link"])
        }
    }

    func cancel(_ card: ConfirmCard) {
        guard card.phase == .ready || card.phase == .resolving else { return }
        card.phase = .done(card.kind == .text ? "Cancelled. Nothing was sent." : "Cancelled.")
        bridge.send(["type": "confirm_result", "action_id": card.actionID, "status": "cancelled"])
    }
}
