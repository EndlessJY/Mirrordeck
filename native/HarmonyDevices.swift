import Foundation
import IOKit
import IOKit.usb

/// Locates the bundled or system `hdc` binary and configures `libusb` search paths.
enum HDCTool {
    static func executableURL() -> URL? {
        let fm = FileManager.default
        if let envPath = ProcessInfo.processInfo.environment["HDC_BIN"],
           !envPath.isEmpty, fm.isExecutableFile(atPath: envPath) {
            return URL(fileURLWithPath: envPath)
        }
        var candidates: [URL] = []
        if let resources = Bundle.main.resourceURL {
            candidates.append(resources.appendingPathComponent("Tools/hdc"))
        }
        candidates.append(URL(fileURLWithPath: "/opt/homebrew/bin/hdc"))
        candidates.append(URL(fileURLWithPath: "/usr/local/bin/hdc"))
        if let pathEnv = ProcessInfo.processInfo.environment["PATH"] {
            for dir in pathEnv.split(separator: ":") where !dir.isEmpty {
                candidates.append(URL(fileURLWithPath: String(dir)).appendingPathComponent("hdc"))
            }
        }
        return candidates.first { fm.isExecutableFile(atPath: $0.path) }
    }

    static func environment(for hdc: URL) -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        let dir = hdc.deletingLastPathComponent().path
        for key in ["DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"] {
            if let existing = env[key], !existing.isEmpty {
                env[key] = "\(dir):\(existing)"
            } else {
                env[key] = dir
            }
        }
        return env
    }
}

/// Watches Huawei / HarmonyOS USB attach & detach events via IOKit (`idVendor == 0x12d1`)
/// with zero polling overhead, triggering an immediate device scan on hotplug.
final class HarmonyUSBMonitor {
    private final class WeakBox {
        weak var monitor: HarmonyUSBMonitor?
        init(_ monitor: HarmonyUSBMonitor) { self.monitor = monitor }
    }

    var onChange: (() -> Void)?
    private var notifyPort: IONotificationPortRef?
    private var addedIterator: io_iterator_t = 0
    private var removedIterator: io_iterator_t = 0
    private var callbackBox: Unmanaged<WeakBox>?
    private let queue = DispatchQueue(label: "uk.agpt.mirrordeck.harmony.usb")
    private let queueKey = DispatchSpecificKey<UInt8>()
    private let stateLock = NSLock()
    private var stopped = false

    init() {
        queue.setSpecific(key: queueKey, value: 1)
    }

    private var isStopped: Bool {
        stateLock.lock()
        defer { stateLock.unlock() }
        return stopped
    }

    func start() {
        stateLock.lock()
        stopped = false
        stateLock.unlock()
        guard notifyPort == nil, let port = IONotificationPortCreate(kIOMainPortDefault) else { return }
        notifyPort = port
        IONotificationPortSetDispatchQueue(port, queue)
        let box = Unmanaged.passRetained(WeakBox(self))
        callbackBox = box
        let context = box.toOpaque()

        let makeDict: () -> CFMutableDictionary? = {
            guard let dict = IOServiceMatching(kIOUSBDeviceClassName) else { return nil }
            let vendor: Int = 0x12d1
            CFDictionarySetValue(
                dict,
                Unmanaged.passUnretained(kUSBVendorID as CFString).toOpaque(),
                Unmanaged.passUnretained(NSNumber(value: vendor)).toOpaque()
            )
            return dict
        }

        if let matchAdd = makeDict() {
            let status = IOServiceAddMatchingNotification(
                port, kIOFirstMatchNotification, matchAdd,
                { refcon, iterator in
                    while case let service = IOIteratorNext(iterator), service != 0 {
                        IOObjectRelease(service)
                    }
                    guard let refcon else { return }
                    let box = Unmanaged<WeakBox>.fromOpaque(refcon).takeUnretainedValue()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak monitor = box.monitor] in
                        guard let monitor, !monitor.isStopped else { return }
                        monitor.onChange?()
                    }
                },
                context, &addedIterator
            )
            if status == KERN_SUCCESS {
                while case let service = IOIteratorNext(addedIterator), service != 0 {
                    IOObjectRelease(service)
                }
            }
        }

        if let matchRemove = makeDict() {
            let status = IOServiceAddMatchingNotification(
                port, kIOTerminatedNotification, matchRemove,
                { refcon, iterator in
                    while case let service = IOIteratorNext(iterator), service != 0 {
                        IOObjectRelease(service)
                    }
                    guard let refcon else { return }
                    let box = Unmanaged<WeakBox>.fromOpaque(refcon).takeUnretainedValue()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak monitor = box.monitor] in
                        guard let monitor, !monitor.isStopped else { return }
                        monitor.onChange?()
                    }
                },
                context, &removedIterator
            )
            if status == KERN_SUCCESS {
                while case let service = IOIteratorNext(removedIterator), service != 0 {
                    IOObjectRelease(service)
                }
            }
        }
    }

    func stop() {
        stateLock.lock()
        stopped = true
        stateLock.unlock()
        let teardown = {
            if self.addedIterator != 0 { IOObjectRelease(self.addedIterator); self.addedIterator = 0 }
            if self.removedIterator != 0 { IOObjectRelease(self.removedIterator); self.removedIterator = 0 }
            if let port = self.notifyPort {
                IONotificationPortSetDispatchQueue(port, nil)
                IONotificationPortDestroy(port)
                self.notifyPort = nil
            }
            if let box = self.callbackBox {
                box.takeUnretainedValue().monitor = nil
                box.release()
                self.callbackBox = nil
            }
        }
        if DispatchQueue.getSpecific(key: queueKey) != nil {
            teardown()
        } else {
            queue.sync(execute: teardown)
        }
    }

    deinit { stop() }
}
