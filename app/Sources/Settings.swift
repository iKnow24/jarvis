import Foundation

/// App-side settings: the repo path (baked into Info.plist by the build script) and the bits of
/// config.json the app needs (hotkey, voice). Model choices live in config.json and the brain.
struct Settings {
    let repoPath: String
    let hotkey: String
    let speakRepliesDefault: Bool
    let voice: String

    static func load() -> Settings {
        let repo = (Bundle.main.object(forInfoDictionaryKey: "JarvisRepoPath") as? String)
            ?? (NSHomeDirectory() + "/Documents/Code/jarvis")
        var json: [String: Any] = [:]
        if let data = FileManager.default.contents(atPath: repo + "/config.json"),
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            json = obj
        }
        return Settings(
            repoPath: repo,
            hotkey: json["hotkey"] as? String ?? "ctrl+option+j",
            speakRepliesDefault: json["speak_replies"] as? Bool ?? true,
            voice: json["voice"] as? String ?? ""
        )
    }
}

enum Paths {
    static let support = NSHomeDirectory() + "/Library/Application Support/Jarvis"
    static let usageLog = support + "/usage.jsonl"
    static let logs = NSHomeDirectory() + "/Library/Logs/Jarvis"
    static let agentLog = logs + "/agent.log"
}
