import AppKit
import AVFoundation

enum IOSPreviewFrames {
    static func useRGB(on output: AVCaptureVideoDataOutput) {
        if output.availableVideoPixelFormatTypes.contains(kCVPixelFormatType_32BGRA) {
            output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        }
    }

    static func display(_ sample: CMSampleBuffer, on layer: AVSampleBufferDisplayLayer) {
        if let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: true)
            as? [NSMutableDictionary] {
            attachments.first?[kCMSampleAttachmentKey_DisplayImmediately] = true
        }
        let renderer = layer.sampleBufferRenderer
        if renderer.requiresFlushToResumeDecoding || renderer.status == .failed { renderer.flush() }
        if renderer.isReadyForMoreMediaData { renderer.enqueue(sample) }
    }
}

/// The USB serial and the CMIO source ID use different namespaces. When
/// automatic matching is ambiguous, let the user associate the live picture.
final class IOSSourcePicker: NSObject {
    private static var active: [String: IOSSourcePicker] = [:]
    private let alert = NSAlert()
    private let sources: [AVCaptureDevice]
    private var previews: [IOSSourcePreview] = []
    private var selection: AVCaptureDevice?
    private var presented = false
    private var finish: (() -> Void)?

    private init(sources: [AVCaptureDevice]) {
        self.sources = sources.sorted { $0.uniqueID < $1.uniqueID }
    }

    static func show(for device: ADBDevice, sources: [AVCaptureDevice], matching targetSize: [Int]? = nil,
                     completion: @escaping (AVCaptureDevice?, String?) -> Void) {
        let picker = IOSSourcePicker(sources: sources)
        IOSMirrorStore.shared.captureWork.enter()
        active[device.identity] = picker
        picker.present(for: device, matching: targetSize) { source, error in
            completion(source, error)
            IOSMirrorStore.shared.captureWork.leave()
        }
    }

    static func cancel(for deviceID: String) {
        active[deviceID]?.dismiss(.cancel)
    }

    private func present(for device: ADBDevice, matching targetSize: [Int]?, completion: @escaping (AVCaptureDevice?, String?) -> Void) {
        alert.messageText = "选择「\(device.title)」的投屏画面"
        alert.informativeText = "在目标手机上打开控制中心，选取显示该变化的画面。幕台会记住这台手机的画面源。"
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        let stride: CGFloat = 155
        let strip = NSView(frame: NSRect(x: 0, y: 0, width: stride * CGFloat(sources.count), height: 234))
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: min(strip.frame.width, stride * 3), height: 250))
        scroll.hasHorizontalScroller = sources.count > 3
        scroll.drawsBackground = false
        scroll.documentView = strip
        var sizes: [Int: [Int]] = [:]
        for (index, source) in sources.enumerated() {
            let x = CGFloat(index) * stride
            let button = NSButton(title: "选取画面 \(index + 1)", target: self, action: #selector(selectSource(_:)))
            button.tag = index
            button.isEnabled = false
            button.bezelStyle = .rounded
            button.frame = NSRect(x: x + 5, y: 0, width: stride - 10, height: 28)
            strip.addSubview(button)
            let preview = IOSSourcePreview(frame: NSRect(x: x + 5, y: 33, width: stride - 10, height: 197))
            strip.addSubview(preview)
            previews.append(preview)
            preview.start(source: source) { [weak self] size in
                button.isEnabled = true
                guard let self, let targetSize, self.finish != nil else { return }
                sizes[index] = size
                guard sizes.count == self.sources.count else { return }
                let matches = sizes.filter { $0.value == targetSize }
                if matches.count == 1, let index = matches.first?.key {
                    self.accept(index)
                }
            }
        }
        alert.accessoryView = scroll
        finish = { [self] in
            finish = nil
            if Self.active[device.identity] === self { Self.active.removeValue(forKey: device.identity) }
            let group = DispatchGroup()
            for preview in previews { group.enter(); preview.stop { group.leave() } }
            group.notify(queue: .main) {
                if let source = self.selection, !source.isConnected {
                    completion(nil, "选取的画面源已断开，请重试。")
                } else {
                    completion(self.selection, nil)
                }
            }
        }
        let show = { [self] in
            guard finish != nil else { return }
            presented = true
            if let parent = NSApp.mainWindow, parent.attachedSheet == nil {
                alert.beginSheetModal(for: parent) { _ in self.finish?() }
            } else {
                // A second chooser can open while the main window has a sheet.
                // Keep the main queue available for live frames and cancellation.
                alert.layout()
                alert.buttons[0].target = self
                alert.buttons[0].action = #selector(cancelWindow)
                alert.window.styleMask.remove(.closable)
                alert.window.makeKeyAndOrderFront(nil)
            }
        }
        // Keep quick, unambiguous matches in the device page. If frames are
        // late, the chooser observes the same sessions without restarting them.
        if targetSize == nil { show() }
        else { DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: show) }
    }

    @objc private func selectSource(_ sender: NSButton) {
        accept(sender.tag)
    }

    @objc private func cancelWindow() { dismiss(.cancel) }

    private func accept(_ index: Int) {
        guard finish != nil, selection == nil else { return }
        selection = sources[index]
        dismiss(.OK)
    }

    private func dismiss(_ response: NSApplication.ModalResponse) {
        if !presented {
            finish?()
        } else if let parent = alert.window.sheetParent {
            parent.endSheet(alert.window, returnCode: response)
        } else {
            alert.window.orderOut(nil)
            finish?()
        }
    }
}

private final class IOSSourcePreview: NSView, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let queue = DispatchQueue(label: "mirrordeck.ios-source-preview")
    private let session = AVCaptureSession()
    private let output = AVCaptureVideoDataOutput()
    private let display = AVSampleBufferDisplayLayer()
    private var firstFrame: (([Int]) -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = NSColor.black.cgColor
        display.frame = bounds
        display.videoGravity = .resizeAspect
        layer?.addSublayer(display)
    }

    required init?(coder: NSCoder) { nil }

    func start(source: AVCaptureDevice, ready: @escaping ([Int]) -> Void) {
        queue.async {
            guard let input = try? AVCaptureDeviceInput(device: source), self.session.canAddInput(input) else { return }
            self.session.addInput(input)
            guard self.session.canAddOutput(self.output) else { return }
            self.session.addOutput(self.output)
            IOSPreviewFrames.useRGB(on: self.output)
            self.output.alwaysDiscardsLateVideoFrames = true
            self.firstFrame = ready
            self.output.setSampleBufferDelegate(self, queue: self.queue)
            self.session.startRunning()
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let image = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        IOSPreviewFrames.display(sampleBuffer, on: display)
        if let ready = firstFrame {
            firstFrame = nil
            let size = [CVPixelBufferGetWidth(image), CVPixelBufferGetHeight(image)].sorted()
            DispatchQueue.main.async { ready(size) }
        }
    }

    func stop(_ completion: @escaping () -> Void) {
        queue.async {
            self.output.setSampleBufferDelegate(nil, queue: nil)
            self.session.stopRunning()
            self.display.sampleBufferRenderer.flush(removingDisplayedImage: true, completionHandler: nil)
            self.firstFrame = nil
            completion()
        }
    }
}
