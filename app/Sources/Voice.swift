import AVFoundation
import Foundation
import Speech

/// Reads replies aloud with a macOS voice.
final class Speaker: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    @Published var speaking = false
    private let synth = AVSpeechSynthesizer()
    var voiceIdentifier = ""

    override init() {
        super.init()
        synth.delegate = self
    }

    func say(_ text: String) {
        let clean = Speaker.clean(text)
        guard !clean.isEmpty else { return }
        stop()
        let u = AVSpeechUtterance(string: clean)
        if !voiceIdentifier.isEmpty, let v = AVSpeechSynthesisVoice(identifier: voiceIdentifier) {
            u.voice = v
        } else {
            u.voice = AVSpeechSynthesisVoice(language: "en-US")
        }
        u.rate = 0.52
        synth.speak(u)
    }

    func stop() {
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
    }

    /// Strip markdown and wiki-link syntax so it reads naturally.
    static func clean(_ s: String) -> String {
        var t = s
        t = t.replacingOccurrences(of: #"\[\[([^\]|]+)\|([^\]]+)\]\]"#, with: "$2", options: .regularExpression)
        t = t.replacingOccurrences(of: #"\[\[([^\]]+)\]\]"#, with: "$1", options: .regularExpression)
        t = t.replacingOccurrences(of: #"\[([^\]]+)\]\([^)]+\)"#, with: "$1", options: .regularExpression)
        t = t.replacingOccurrences(of: #"[*_`#>]"#, with: "", options: .regularExpression)
        t = t.replacingOccurrences(of: "·", with: ",")
        t = t.replacingOccurrences(of: "→", with: " to ")
        t = t.replacingOccurrences(of: #"(?m)^\s*-\s+"#, with: "", options: .regularExpression)
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didStart u: AVSpeechUtterance) {
        DispatchQueue.main.async { self.speaking = true }
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) {
        DispatchQueue.main.async { self.speaking = false }
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel u: AVSpeechUtterance) {
        DispatchQueue.main.async { self.speaking = false }
    }
}

/// Push-to-talk dictation with Apple's on-device speech recognition. Stops after a short pause.
final class Listener: ObservableObject {
    @Published var listening = false
    @Published var partial = ""

    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    private let engine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var silenceTimer: Timer?
    private var onDone: ((String) -> Void)?

    func toggle(onDone: @escaping (String) -> Void, onError: @escaping (String) -> Void) {
        if listening { finish(); return }
        self.onDone = onDone
        SFSpeechRecognizer.requestAuthorization { status in
            DispatchQueue.main.async {
                guard status == .authorized else {
                    onError("Speech recognition is off for Jarvis. Turn it on in System Settings › Privacy & Security › Speech Recognition.")
                    return
                }
                AVCaptureDevice.requestAccess(for: .audio) { ok in
                    DispatchQueue.main.async {
                        guard ok else {
                            onError("The microphone is off for Jarvis. Turn it on in System Settings › Privacy & Security › Microphone.")
                            return
                        }
                        self.begin(onError: onError)
                    }
                }
            }
        }
    }

    private func begin(onError: (String) -> Void) {
        guard let rec = recognizer, rec.isAvailable else {
            onError("Speech recognition isn't available right now.")
            return
        }
        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        if rec.supportsOnDeviceRecognition { req.requiresOnDeviceRecognition = true }
        request = req
        let node = engine.inputNode
        let format = node.outputFormat(forBus: 0)
        node.removeTap(onBus: 0)
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { buf, _ in req.append(buf) }
        engine.prepare()
        do { try engine.start() } catch {
            node.removeTap(onBus: 0)
            onError("Couldn't start the microphone: \(error.localizedDescription)")
            return
        }
        partial = ""
        listening = true
        task = rec.recognitionTask(with: req) { [weak self] result, error in
            DispatchQueue.main.async {
                guard let self, self.listening else { return }
                if let result {
                    self.partial = result.bestTranscription.formattedString
                    self.armSilence(1.6)
                    if result.isFinal { self.finish() }
                }
                if error != nil { self.finish() }
            }
        }
        armSilence(7)                                    // nothing said at all: give up after 7 s
    }

    private func armSilence(_ seconds: Double) {
        silenceTimer?.invalidate()
        silenceTimer = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
            self?.finish()
        }
    }

    func finish() {
        guard listening else { return }
        listening = false
        silenceTimer?.invalidate()
        engine.stop()
        engine.inputNode.removeTap(onBus: 0)
        request?.endAudio()
        task?.cancel()
        task = nil
        request = nil
        let text = partial.trimmingCharacters(in: .whitespacesAndNewlines)
        onDone?(text)
    }
}
