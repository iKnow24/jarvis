import SwiftUI

struct PromptView: View {
    @EnvironmentObject var state: AppState
    @ObservedObject private var listener = AppState.shared.listener
    @ObservedObject private var speaker = AppState.shared.speaker
    @State private var input = ""
    @FocusState private var focused: Bool

    private let hints = [
        "what's due this week?",
        "what's on my list today?",
        "take a note: ",
        "text me \"testing Jarvis\"",
        "!help me plan my week",
    ]

    var body: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                Image(systemName: "sparkles").font(.title2).foregroundStyle(.tint)
                TextField(listener.listening ? "Listening…" : "Ask Jarvis…   (start with ! for \(state.strongModel))",
                          text: $input)
                    .textFieldStyle(.plain)
                    .font(.system(size: 18))
                    .focused($focused)
                    .onSubmit(send)
                    .disabled(state.busy)
                Button(action: toggleMic) {
                    Image(systemName: listener.listening ? "mic.fill" : "mic")
                        .font(.title3)
                        .foregroundStyle(listener.listening ? Color.red : Color.secondary)
                }
                .buttonStyle(.plain)
                .keyboardShortcut("l", modifiers: .command)
                .help("Talk to Jarvis (⌘L)")
                .disabled(state.busy)
            }
            .padding(12)
            .background(RoundedRectangle(cornerRadius: 10).fill(Color.primary.opacity(0.07)))

            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if state.items.isEmpty { hintList }
                        ForEach(state.items) { item in
                            ItemRow(item: item).id(item.id)
                        }
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 4)
                }
                .onChange(of: state.items.count) { _ in
                    withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                }
            }

            HStack(spacing: 10) {
                if state.busy {
                    ProgressView().controlSize(.small)
                    Text(state.status).foregroundStyle(.secondary)
                } else {
                    Text(state.lastMeta.isEmpty ? "\(state.defaultModel) · this month \(state.monthText)"
                                                : "\(state.lastMeta) · this month \(state.monthText)")
                        .foregroundStyle(.secondary)
                }
                Spacer()
                if speaker.speaking {
                    Button("Stop talking") { speaker.stop() }.buttonStyle(.link)
                }
                Button("New chat") { state.newConversation() }
                    .buttonStyle(.link)
                    .disabled(state.busy)
            }
            .font(.caption)
            .lineLimit(1)
        }
        .padding(14)
        .frame(width: PanelController.size.width, height: PanelController.size.height)
        .background(VisualEffect().clipShape(RoundedRectangle(cornerRadius: 16)))
        .clipShape(RoundedRectangle(cornerRadius: 16))
        .onReceive(NotificationCenter.default.publisher(for: .jarvisFocus)) { _ in focused = true }
        .onExitCommand { PanelController.shared.hide() }
        .onChange(of: listener.partial) { text in
            if listener.listening { input = text }
        }
    }

    private var hintList: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Try").font(.caption).foregroundStyle(.secondary)
            ForEach(hints, id: \.self) { h in
                Button(h) {
                    if h.hasSuffix(": ") { input = h; focused = true } else { state.ask(h) }
                }
                .buttonStyle(.link)
            }
            Text("Esc hides this panel · \(state.hotkeyLabel) brings it back · ⌘L to talk")
                .font(.caption).foregroundStyle(.secondary).padding(.top, 6)
        }
    }

    private func send() {
        let t = input
        input = ""
        state.ask(t)
    }

    private func toggleMic() {
        state.speaker.stop()
        listener.toggle(onDone: { text in
            input = ""
            if !text.isEmpty { state.ask(text) }
        }, onError: { msg in
            state.items.append(ChatItem(kind: .error, text: msg))
        })
    }
}

struct ItemRow: View {
    let item: ChatItem

    var body: some View {
        switch item.kind {
        case .user:
            HStack {
                Spacer(minLength: 40)
                Text(item.text)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Color.accentColor.opacity(0.18)))
                    .textSelection(.enabled)
            }
        case .jarvis:
            VStack(alignment: .leading, spacing: 3) {
                Text(Display.markdown(item.text))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                if !item.meta.isEmpty {
                    Text(item.meta).font(.caption2).foregroundStyle(.tertiary)
                }
            }
        case .error:
            Label { Text(item.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true) }
                icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange) }
        case .note:
            Text(item.text).font(.callout).foregroundStyle(.secondary)
        case .card:
            if let card = item.card { ConfirmCardView(card: card) }
        }
    }
}

enum Display {
    /// Wiki links read as plain names in the panel.
    static func clean(_ s: String) -> String {
        var t = s.replacingOccurrences(of: #"\[\[([^\]|]+)\|([^\]]+)\]\]"#, with: "$2", options: .regularExpression)
        t = t.replacingOccurrences(of: #"\[\[([^\]]+)\]\]"#, with: "$1", options: .regularExpression)
        return t
    }

    static func markdown(_ s: String) -> AttributedString {
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: clean(s), options: opts)) ?? AttributedString(clean(s))
    }
}

struct ConfirmCardView: View {
    @ObservedObject var card: ConfirmCard
    @EnvironmentObject var state: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(card.kind == .text ? "Send this iMessage?" : "Call?",
                  systemImage: card.kind == .text ? "message.fill" : "phone.fill")
                .font(.headline)

            switch card.phase {
            case .resolving:
                HStack { ProgressView().controlSize(.small); Text("Looking up “\(card.to)” in Contacts…") }
            case .ready:
                recipient
                if card.kind == .text { bubble }
                HStack {
                    Button("Cancel") { state.cancel(card) }
                    Spacer()
                    Button(card.kind == .text ? "Send" : "Call") { state.approve(card) }
                        .buttonStyle(.borderedProminent)
                        .disabled(card.chosen == nil)
                }
            case .working:
                if card.kind == .text { bubble }
                HStack { ProgressView().controlSize(.small); Text("Sending…") }
            case .done(let result):
                if card.kind == .text { bubble.opacity(0.6) }
                Text(result).font(.callout).foregroundStyle(.secondary)
            }
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 10).strokeBorder(Color.accentColor.opacity(0.6)))
    }

    @ViewBuilder private var recipient: some View {
        if let p = card.problem {
            Text(p).font(.callout).foregroundStyle(.orange)
        }
        if card.candidates.isEmpty {
            Text("No contact matches “\(card.to)”. Type a number or iMessage email:").font(.callout)
            TextField("+1 813 555 0100", text: $card.manual).textFieldStyle(.roundedBorder)
        } else if card.candidates.count == 1, let c = card.candidates.first {
            Text("To: **\(c.name)**  \(c.label) \(c.value)")
        } else {
            Picker("To:", selection: $card.selected) {
                ForEach(card.candidates.indices, id: \.self) { i in
                    let c = card.candidates[i]
                    Text("\(c.name) · \(c.label) \(c.value)").tag(i)
                }
            }
        }
    }

    private var bubble: some View {
        Text(card.message)
            .padding(.horizontal, 10).padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: 12).fill(Color.blue.opacity(0.85)))
            .foregroundStyle(.white)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}
