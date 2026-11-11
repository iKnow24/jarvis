import Foundation

/// Runs the Python brain (`agent/.venv/bin/python -m jarvis_agent.server`) and speaks JSON lines with it.
final class AgentBridge {
    private let repo: String
    private let onEvent: ([String: Any]) -> Void
    private var process: Process?
    private var input: FileHandle?
    private var buffer = Data()
    private var stopping = false
    private var recentExits: [Date] = []

    init(repo: String, onEvent: @escaping ([String: Any]) -> Void) {
        self.repo = repo
        self.onEvent = onEvent
    }

    var pythonPath: String { repo + "/agent/.venv/bin/python" }

    func start() {
        stopping = false
        guard FileManager.default.isExecutableFile(atPath: pythonPath) else {
            emit(["type": "fatal", "text": "The brain isn't installed. In Terminal run: cd \(repo) && scripts/setup.sh"])
            return
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: pythonPath)
        p.arguments = ["-m", "jarvis_agent.server"]
        p.currentDirectoryURL = URL(fileURLWithPath: repo + "/agent")
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        env["JARVIS_CONFIG"] = repo + "/config.json"
        p.environment = env

        let inPipe = Pipe(), outPipe = Pipe(), errPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        p.standardError = errPipe
        outPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if !d.isEmpty { self?.consume(d) }
        }
        errPipe.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            if !d.isEmpty { AgentBridge.appendLog(d) }
        }
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async { self?.didExit(code: proc.terminationStatus) }
        }
        do {
            try p.run()
            process = p
            input = inPipe.fileHandleForWriting
        } catch {
            emit(["type": "fatal", "text": "Couldn't start the brain: \(error.localizedDescription)"])
        }
    }

    func stop() {
        stopping = true
        process?.terminate()
        process = nil
    }

    func restart() {
        stop()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { self.start() }
    }

    func send(_ obj: [String: Any]) {
        guard let input, var data = try? JSONSerialization.data(withJSONObject: obj) else { return }
        data.append(0x0A)
        do { try input.write(contentsOf: data) } catch {
            emit(["type": "error", "id": obj["id"] ?? "", "text": "Lost the brain process; restarting it. Try again."])
            restart()
        }
    }

    private func consume(_ d: Data) {          // called on the pipe's queue
        buffer.append(d)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer.subdata(in: buffer.startIndex..<nl)
            buffer.removeSubrange(buffer.startIndex...nl)
            if let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] {
                emit(obj)
            }
        }
    }

    private func emit(_ obj: [String: Any]) {
        DispatchQueue.main.async { self.onEvent(obj) }
    }

    private func didExit(code: Int32) {
        process = nil
        input = nil
        if stopping { return }
        recentExits = recentExits.filter { $0.timeIntervalSinceNow > -60 } + [Date()]
        if recentExits.count > 3 {
            emit(["type": "fatal", "text": "The brain keeps crashing (see ~/Library/Logs/Jarvis/agent.log). Use Restart brain after fixing it."])
            return
        }
        emit(["type": "restarted"])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.start() }
    }

    static func appendLog(_ d: Data) {
        let fm = FileManager.default
        try? fm.createDirectory(atPath: Paths.logs, withIntermediateDirectories: true)
        if !fm.fileExists(atPath: Paths.agentLog) { fm.createFile(atPath: Paths.agentLog, contents: nil) }
        if let h = FileHandle(forWritingAtPath: Paths.agentLog) {
            h.seekToEndOfFile()
            h.write(d)
            try? h.close()
        }
    }
}
