// Clipboard helper: when the copied text is one of the texts in ~/.aoa/outbox/ plus
// terminal indents or line breaks, replace it with the clean saved text.
// Build and start: see ~/.aoa/bin/clipfix-install
import AppKit

let home = ProcessInfo.processInfo.environment["AOA_HOME"] ?? NSHomeDirectory() + "/.aoa"
let outbox = URL(fileURLWithPath: home + "/outbox")
let pb = NSPasteboard.general
let fm = FileManager.default

func squeeze(_ s: String) -> String {
    String(String.UnicodeScalarView(s.unicodeScalars.filter { !CharacterSet.whitespacesAndNewlines.contains($0) }))
}

func cleanVersion(of copied: String) -> String? {
    let want = squeeze(copied)
    guard want.count >= 8 else { return nil }
    let keys: [URLResourceKey] = [.contentModificationDateKey]
    guard let files = try? fm.contentsOfDirectory(at: outbox, includingPropertiesForKeys: keys) else { return nil }
    let cutoff = Date().addingTimeInterval(-7 * 86400)
    let recent = files
        .filter { $0.pathExtension == "txt" }
        .compactMap { url -> (URL, Date)? in
            guard let d = try? url.resourceValues(forKeys: Set(keys)).contentModificationDate, d > cutoff else { return nil }
            return (url, d)
        }
        .sorted { $0.1 > $1.1 }
        .prefix(40)
    for (url, _) in recent {
        guard let raw = try? String(contentsOf: url, encoding: .utf8) else { continue }
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if squeeze(text) == want { return text == copied ? nil : text }
    }
    return nil
}

var seen = pb.changeCount
while true {
    Thread.sleep(forTimeInterval: 0.3)
    guard pb.changeCount != seen else { continue }
    seen = pb.changeCount
    guard let copied = pb.string(forType: .string), copied.utf8.count < 50_000 else { continue }
    if let clean = cleanVersion(of: copied) {
        pb.clearContents()
        pb.setString(clean, forType: .string)
        seen = pb.changeCount
    }
}
