import Foundation
import SwiftUI

// Stubs only for symbols referenced by UpdatePromptView inside UpdateChecker.swift.
final class MirrorStore: ObservableObject {
    static let shared = MirrorStore()
    var windowCount = 0
}
final class IOSMirrorStore: ObservableObject {
    static let shared = IOSMirrorStore()
    var open: Set<String> = []
}
enum Theme {
    static let accent = Color.accentColor
}
extension View {
    func secondaryPanelSize(width: CGFloat) -> some View { self }
}

@main
struct UpdateCheckerTests {
    static func main() {
        // 1) Version comparison
        assert(UpdateChecker.isNewer("4.0.12", than: "4.0.0"))
        assert(UpdateChecker.isNewer("4.0.12", than: "4.0.9"))
        assert(UpdateChecker.isNewer("4.1.0", than: "4.0.99"))
        assert(!UpdateChecker.isNewer("4.0.9", than: "4.0.9"))
        assert(!UpdateChecker.isNewer("4.0.8", than: "4.0.9"))

        // 2) HTTPS-only enforcement
        assert(UpdateChecker.validatedUpdateURL("https://github.com/EndlessJY/Mirrordeck/releases/download/v4.0.12/Mirrordeck-macOS-arm64.zip",
                                                allowLocalLoopbackHTTP: false) != nil)
        assert(UpdateChecker.validatedUpdateURL("http://example.com/Mirrordeck-macOS-arm64.zip",
                                                allowLocalLoopbackHTTP: false) == nil)
        assert(UpdateChecker.validatedUpdateURL("file:///tmp/evil.zip",
                                                allowLocalLoopbackHTTP: false) == nil)
        assert(UpdateChecker.validatedUpdateURL("ftp://example.com/app.zip",
                                                allowLocalLoopbackHTTP: false) == nil)
        assert(UpdateChecker.validatedUpdateURL("http://127.0.0.1:8080/app.zip",
                                                allowLocalLoopbackHTTP: false) == nil)
        assert(UpdateChecker.validatedUpdateURL("http://localhost:8080/app.zip",
                                                allowLocalLoopbackHTTP: false) == nil)
        // Explicit local test opt-in permits only loopback HTTP, never remote HTTP or file://
        assert(UpdateChecker.validatedUpdateURL("http://127.0.0.1:8080/app.zip",
                                                allowLocalLoopbackHTTP: true) != nil)
        assert(UpdateChecker.validatedUpdateURL("http://localhost:8080/app.zip",
                                                allowLocalLoopbackHTTP: true) != nil)
        assert(UpdateChecker.validatedUpdateURL("http://example.com/app.zip",
                                                allowLocalLoopbackHTTP: true) == nil)
        assert(UpdateChecker.validatedUpdateURL("http://127.0.0.1.evil.com/app.zip",
                                                allowLocalLoopbackHTTP: true) == nil)
        assert(UpdateChecker.validatedUpdateURL("file:///tmp/evil.zip",
                                                allowLocalLoopbackHTTP: true) == nil)

        // 3) GitHub Releases parsing & non-HTTPS URL filtering
        let releasesJSON: [[String: Any]] = [
            [
                "tag_name": "v4.0.15",
                "draft": false,
                "prerelease": false,
                "html_url": "https://github.com/EndlessJY/Mirrordeck/releases/tag/v4.0.15",
                "body": "## 本次更新\n- 支持鸿蒙设备发现；修复 iOS 多机选择\n- 加固在线更新校验",
                "assets": [
                    ["name": "Mirrordeck-macOS-arm64.zip",
                     "browser_download_url": "https://github.com/EndlessJY/Mirrordeck/releases/download/v4.0.15/Mirrordeck-macOS-arm64.zip"],
                    ["name": "Mirrordeck-macOS-arm64.zip.sha256",
                     "browser_download_url": "https://github.com/EndlessJY/Mirrordeck/releases/download/v4.0.15/Mirrordeck-macOS-arm64.zip.sha256"]
                ]
            ],
            [
                "tag_name": "v4.0.14",
                "draft": false,
                "prerelease": false,
                "html_url": "https://github.com/EndlessJY/Mirrordeck/releases/tag/v4.0.14",
                "body": "- 之前的修复",
                "assets": []
            ]
        ]
        let parsed = UpdateChecker.newest(in: releasesJSON, after: "4.0.13", allowLocalLoopbackHTTP: false)
        assert(parsed?.version == "4.0.15")
        assert(parsed?.archive?.scheme == "https")
        assert(parsed?.checksum?.scheme == "https")
        assert(parsed?.changes == ["支持鸿蒙设备发现", "修复 iOS 多机选择", "加固在线更新校验", "之前的修复"])

        let insecureReleases: [[String: Any]] = [
            [
                "tag_name": "v4.0.20",
                "draft": false,
                "prerelease": false,
                "html_url": "https://github.com/EndlessJY/Mirrordeck/releases/tag/v4.0.20",
                "body": "- insecure assets",
                "assets": [
                    ["name": "Mirrordeck-macOS-arm64.zip",
                     "browser_download_url": "http://example.com/Mirrordeck-macOS-arm64.zip"],
                    ["name": "Mirrordeck-macOS-arm64.zip.sha256",
                     "browser_download_url": "file:///tmp/fake.sha256"]
                ]
            ]
        ]
        let parsedInsecure = UpdateChecker.newest(in: insecureReleases, after: "4.0.15", allowLocalLoopbackHTTP: false)
        assert(parsedInsecure?.archive == nil && parsedInsecure?.checksum == nil,
               "Non-HTTPS archive and checksum URLs must be rejected")

        // 4) Isolated UUID 0700 work folder per update attempt
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("update-checker-test-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: tmp) }
        try! fm.createDirectory(at: tmp, withIntermediateDirectories: true)

        let wf1 = try! UpdateChecker.makeWorkFolder(baseTempDirectory: tmp.path)
        let wf2 = try! UpdateChecker.makeWorkFolder(baseTempDirectory: tmp.path)
        assert(wf1 != wf2, "Each update attempt must get a unique UUID work folder")
        assert(wf1.lastPathComponent.hasPrefix("Mirrordeck-update-"))
        let attrs = try! fm.attributesOfItem(atPath: wf1.path)
        let perms = (attrs[.posixPermissions] as? NSNumber)?.intValue
        assert(perms == 0o700, "Work folder must be created with 0700 permissions, got: \(String(describing: perms))")

        // 5) Subprocess environment whitelist
        let dirtyEnv: [String: String] = [
            "HOME": "/Users/tester",
            "USER": "tester",
            "LANG": "en_US.UTF-8",
            "LC_ALL": "zh_CN.UTF-8",
            "PATH": "/tmp/evil:/usr/bin",
            "TMPDIR": "/tmp/oacp-ephemeral-123/tmp",
            "DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib",
            "DYLD_LIBRARY_PATH": "/tmp/evil",
            "DYLD_FALLBACK_LIBRARY_PATH": "/tmp/evil",
            "HTTP_PROXY": "http://127.0.0.1:9999",
            "HTTPS_PROXY": "http://127.0.0.1:9999",
            "ALL_PROXY": "socks5://127.0.0.1:9999",
            "http_proxy": "http://127.0.0.1:9999",
            "https_proxy": "http://127.0.0.1:9999",
            "ELECTRON_RUN_AS_NODE": "1",
            "NODE_OPTIONS": "--require /tmp/evil.js",
            "SECRET_TOKEN": "top-secret"
        ]
        let cleanEnv = UpdateChecker.filteredSubprocessEnvironment(
            dirtyEnv,
            systemTempProvider: { tmp.path },
            fallbackTempDirectory: "/tmp"
        )
        assert(cleanEnv["HOME"] == "/Users/tester")
        assert(cleanEnv["USER"] == "tester")
        assert(cleanEnv["LANG"] == "en_US.UTF-8")
        assert(cleanEnv["LC_ALL"] == "zh_CN.UTF-8")
        assert(cleanEnv["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin")
        assert(cleanEnv["TMPDIR"] == tmp.path, "Ephemeral TMPDIR must be replaced with a usable long-lived temp dir")
        assert(cleanEnv["DYLD_INSERT_LIBRARIES"] == nil)
        assert(cleanEnv["DYLD_LIBRARY_PATH"] == nil)
        assert(cleanEnv["DYLD_FALLBACK_LIBRARY_PATH"] == nil)
        assert(cleanEnv["HTTP_PROXY"] == nil && cleanEnv["HTTPS_PROXY"] == nil && cleanEnv["ALL_PROXY"] == nil)
        assert(cleanEnv["http_proxy"] == nil && cleanEnv["https_proxy"] == nil)
        assert(cleanEnv["ELECTRON_RUN_AS_NODE"] == nil && cleanEnv["NODE_OPTIONS"] == nil)
        assert(cleanEnv["SECRET_TOKEN"] == nil)

        // 6) End-to-end prepare(): valid SHA-256 + signed 幕台.app, mismatch rejection, tamper rejection & cleanup
        let srcApp = tmp.appendingPathComponent("src/幕台.app", isDirectory: true)
        let macOSDir = srcApp.appendingPathComponent("Contents/MacOS", isDirectory: true)
        try! fm.createDirectory(at: macOSDir, withIntermediateDirectories: true)
        let plist = """
        <?xml version="1.0" encoding="UTF-8"?>
        <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
        <plist version="1.0"><dict>
          <key>CFBundleExecutable</key><string>Mirrordeck</string>
          <key>CFBundleIdentifier</key><string>uk.agpt.mirrordeck</string>
          <key>CFBundleShortVersionString</key><string>4.0.15</string>
        </dict></plist>
        """
        try! plist.write(to: srcApp.appendingPathComponent("Contents/Info.plist"), atomically: true, encoding: .utf8)
        try! fm.copyItem(at: URL(fileURLWithPath: "/usr/bin/true"), to: macOSDir.appendingPathComponent("Mirrordeck"))

        func runTool(_ path: String, _ args: [String]) -> String {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: path)
            p.arguments = args
            let pipe = Pipe()
            p.standardOutput = pipe
            try! p.run()
            let out = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            p.waitUntilExit()
            assert(p.terminationStatus == 0, "\(path) \(args) failed")
            return out
        }

        _ = runTool("/usr/bin/codesign", ["--force", "--deep", "--sign", "-", srcApp.path])

        let validWork = try! UpdateChecker.makeWorkFolder(baseTempDirectory: tmp.path)
        let validZip = validWork.appendingPathComponent("Mirrordeck-macOS-arm64.zip")
        _ = runTool("/usr/bin/ditto", ["-c", "-k", "--keepParent", srcApp.path, validZip.path])
        let validSha = String(runTool("/usr/bin/shasum", ["-a", "256", validZip.path]).split(whereSeparator: \.isWhitespace).first!)

        let okResult = UpdateChecker.prepare(archive: validZip, expected: validSha, version: "4.0.15",
                                             expectedBundleID: "uk.agpt.mirrordeck")
        switch okResult {
        case .success(let appURL):
            assert(appURL.lastPathComponent == "幕台.app")
            assert(!fm.fileExists(atPath: validZip.path), "Archive should be removed after successful prepare")
        case .failure(let err):
            assertionFailure("Valid signed archive prepare failed: \(err.text)")
        }

        // SHA-256 mismatch must fail and clean up
        let badShaWork = try! UpdateChecker.makeWorkFolder(baseTempDirectory: tmp.path)
        let badShaZip = badShaWork.appendingPathComponent("Mirrordeck-macOS-arm64.zip")
        _ = runTool("/usr/bin/ditto", ["-c", "-k", "--keepParent", srcApp.path, badShaZip.path])
        let badShaResult = UpdateChecker.prepare(archive: badShaZip, expected: String(repeating: "0", count: 64),
                                                 version: "4.0.15", expectedBundleID: "uk.agpt.mirrordeck")
        if case .success = badShaResult {
            assertionFailure("SHA-256 mismatch must be rejected")
        }
        assert(!fm.fileExists(atPath: badShaZip.path), "Failed prepare must remove archive")

        // Tampered app (broken signature) must fail even with matching archive SHA-256 and clean up
        try! "tampered".write(to: srcApp.appendingPathComponent("Contents/tamper.txt"), atomically: true, encoding: .utf8)
        let tamperWork = try! UpdateChecker.makeWorkFolder(baseTempDirectory: tmp.path)
        let tamperZip = tamperWork.appendingPathComponent("Mirrordeck-macOS-arm64.zip")
        _ = runTool("/usr/bin/ditto", ["-c", "-k", "--keepParent", srcApp.path, tamperZip.path])
        let tamperSha = String(runTool("/usr/bin/shasum", ["-a", "256", tamperZip.path]).split(whereSeparator: \.isWhitespace).first!)
        let tamperResult = UpdateChecker.prepare(archive: tamperZip, expected: tamperSha, version: "4.0.15",
                                                 expectedBundleID: "uk.agpt.mirrordeck")
        if case .success = tamperResult {
            assertionFailure("Tampered app must fail codesign verification")
        }
        assert(!fm.fileExists(atPath: tamperZip.path) && !fm.fileExists(atPath: tamperWork.appendingPathComponent("unpacked").path),
               "Failed prepare must clean up archive and unpacked directory")

        print("UpdateChecker tests passed: version compare, HTTPS enforcement, GitHub Releases parsing, 0700 UUID work folder, subprocess env whitelist, SHA-256 & codesign verification")
    }
}
