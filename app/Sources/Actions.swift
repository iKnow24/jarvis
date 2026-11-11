import AppKit
import Contacts
import Foundation

/// A way to reach someone: a phone number or an iMessage email.
struct ContactHandle: Hashable {
    let name: String
    let value: String
    let label: String
}

enum ContactsLookup {
    static func looksLikeHandle(_ s: String) -> Bool {
        if s.contains("@") && s.contains(".") { return true }
        let digits = s.filter(\.isNumber)
        return digits.count >= 7 && s.allSatisfy { $0.isNumber || " +-().".contains($0) }
    }

    /// Finds handles for a name in Contacts. Calls back on the main thread with (handles, problem).
    static func find(_ query: String, phonesOnly: Bool, completion: @escaping ([ContactHandle], String?) -> Void) {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if looksLikeHandle(q) {
            completion([ContactHandle(name: q, value: q, label: "")], nil)
            return
        }
        let store = CNContactStore()
        store.requestAccess(for: .contacts) { granted, _ in
            guard granted else {
                DispatchQueue.main.async {
                    completion([], "Jarvis can't read Contacts. Allow it in System Settings › Privacy & Security › Contacts, or type the number below.")
                }
                return
            }
            DispatchQueue.global(qos: .userInitiated).async {
                let keys: [CNKeyDescriptor] = [
                    CNContactGivenNameKey, CNContactFamilyNameKey, CNContactNicknameKey,
                    CNContactOrganizationNameKey, CNContactPhoneNumbersKey, CNContactEmailAddressesKey,
                ].map { $0 as CNKeyDescriptor }
                var matches = (try? store.unifiedContacts(matching: CNContact.predicateForContacts(matchingName: q),
                                                          keysToFetch: keys)) ?? []
                if matches.isEmpty {                      // nicknames like "Mom" aren't covered by matchingName
                    let req = CNContactFetchRequest(keysToFetch: keys)
                    let needle = q.lowercased()
                    try? store.enumerateContacts(with: req) { c, _ in
                        let full = "\(c.givenName) \(c.familyName)".lowercased()
                        if c.nickname.lowercased() == needle || full.contains(needle)
                            || (!c.organizationName.isEmpty && c.organizationName.lowercased() == needle) {
                            matches.append(c)
                        }
                    }
                }
                var handles: [ContactHandle] = []
                for c in matches.prefix(6) {
                    var name = "\(c.givenName) \(c.familyName)".trimmingCharacters(in: .whitespaces)
                    if name.isEmpty { name = c.nickname.isEmpty ? c.organizationName : c.nickname }
                    let phones = c.phoneNumbers.sorted { rank($0.label) < rank($1.label) }
                    for p in phones {
                        handles.append(ContactHandle(name: name, value: p.value.stringValue, label: pretty(p.label)))
                    }
                    if !phonesOnly {
                        for e in c.emailAddresses {
                            handles.append(ContactHandle(name: name, value: e.value as String, label: pretty(e.label)))
                        }
                    }
                }
                DispatchQueue.main.async { completion(handles, nil) }
            }
        }
    }

    private static func rank(_ label: String?) -> Int {
        switch label {
        case CNLabelPhoneNumberiPhone?: return 0
        case CNLabelPhoneNumberMobile?: return 1
        default: return 2
        }
    }

    private static func pretty(_ label: String?) -> String {
        guard let label else { return "" }
        return CNLabeledValue<NSString>.localizedString(forLabel: label)
    }
}

enum Actions {
    /// Sends an iMessage through the Messages app. Only ever called from a Send-button click.
    static func sendIMessage(to handle: String, text: String) -> (ok: Bool, detail: String) {
        let script = [
            "on run argv",
            "set theHandle to item 1 of argv",
            "set theText to item 2 of argv",
            "tell application \"Messages\"",
            "set svc to 1st account whose service type = iMessage",
            "try",
            "send theText to participant theHandle of svc",
            "on error",
            "send theText to buddy theHandle of svc",
            "end try",
            "end tell",
            "end run",
        ]
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = script.flatMap { ["-e", $0] } + [handle, text]   // args, not string-building: no escaping bugs
        let err = Pipe()
        p.standardError = err
        p.standardOutput = Pipe()
        do {
            try p.run()
            p.waitUntilExit()
        } catch {
            return (false, error.localizedDescription)
        }
        if p.terminationStatus == 0 { return (true, "") }
        let msg = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? "unknown error"
        if msg.contains("-1743") || msg.lowercased().contains("not authorized") {
            return (false, "macOS blocked Jarvis from controlling Messages. Allow it in System Settings › Privacy & Security › Automation › Jarvis › Messages.")
        }
        return (false, msg)
    }

    /// Opens the iPhone (Continuity) call prompt. Sharan still taps Call there.
    static func call(_ number: String) -> Bool {
        let digits = number.filter { $0.isNumber || $0 == "+" }
        guard !digits.isEmpty, let url = URL(string: "tel:\(digits)") else { return false }
        return NSWorkspace.shared.open(url)
    }
}
