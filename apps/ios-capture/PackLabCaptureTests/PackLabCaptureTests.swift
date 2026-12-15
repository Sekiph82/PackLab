import XCTest
@testable import PackLabCapture
#if canImport(CoreGraphics) && canImport(ImageIO) && canImport(UniformTypeIdentifiers)
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers
#endif
#if canImport(ARKit) && canImport(UIKit)
import ARKit
import UIKit
#endif
#if canImport(AVFoundation)
import AVFoundation
#endif
#if canImport(CoreVideo)
import CoreVideo
#endif
#if canImport(SwiftUI) && canImport(UIKit)
import SwiftUI
#endif
#if canImport(AVFoundation) && canImport(CoreGraphics)
import CoreGraphics

@MainActor
private final class FakeCameraDeviceControlDriver: CameraDeviceControlDriver {
    let uniqueID: String
    let position: AVCaptureDevice.Position
    var supportsContinuousFocus = true
    var supportsLockedFocus = true
    var supportsFocusPoint = true
    var isAdjustingFocus = false
    var focusMode: CameraDeviceFocusMode?
    var focusPoint: CGPoint?
    var supportsContinuousExposure = true
    var supportsLockedExposure = true
    var minExposureTargetBias: Float = -2
    var maxExposureTargetBias: Float = 2
    var exposureDurationSeconds = 0.008
    var iso: Float = 200
    var exposureTargetBias: Float = 0
    var exposureMode: CameraDeviceExposureMode?
    var supportsContinuousWhiteBalance = true
    var supportsLockedWhiteBalance = true
    var isAdjustingWhiteBalance = false
    var temperatureKelvin: Double? = 4500
    var whiteBalanceMode: CameraDeviceWhiteBalanceMode?
    private(set) var configurationCount = 0
    private(set) var configurationDepth = 0
    private(set) var maximumConfigurationDepth = 0

    init(uniqueID: String, position: AVCaptureDevice.Position = .back) { self.uniqueID = uniqueID; self.position = position }
    func setFocusPoint(_ point: CGPoint) { focusPoint = point }
    func setFocusMode(_ mode: CameraDeviceFocusMode) { focusMode = mode }
    func setExposureTargetBias(_ bias: Float) { exposureTargetBias = bias }
    func setExposureMode(_ mode: CameraDeviceExposureMode) { exposureMode = mode }
    func observedTemperatureKelvin() -> Double? { temperatureKelvin }
    func setWhiteBalanceMode(_ mode: CameraDeviceWhiteBalanceMode) { whiteBalanceMode = mode }
    func lockForConfiguration() throws { configurationCount += 1; configurationDepth += 1; maximumConfigurationDepth = max(maximumConfigurationDepth, configurationDepth) }
    func unlockForConfiguration() { configurationDepth -= 1 }
}

@MainActor
private final class SequenceTrackingService: ARTrackingService {
    private var snapshots: [TrackingSnapshot]
    private var stopped = false
    private var index = 0
    init(_ snapshots: [TrackingSnapshot]) { self.snapshots = snapshots }
    func start() async { stopped = false }
    func stop() async { stopped = true }
    func state() async -> ARTrackingServiceState { stopped ? .idle : .tracking }
    func snapshot() async -> TrackingSnapshot {
        guard !stopped else { return TrackingQualityClassifier.classify(state: .unavailable) }
        let value = snapshots[min(index, snapshots.count - 1)]; index += 1; return value
    }
    func latestPose() async -> PoseSample? { PoseSample(timestamp: Double(index), transform: CoordinateTransform.identity.values, tracking: .normal) }
    func localizationEpoch() async -> Int { index }
    func resetDiagnostics() async -> [ResetDiagnosticEvent] { [] }
}

@MainActor
private final class SequenceMotionService: MotionService {
    private var index = 0
    private var stopped = false
    func start() async { stopped = false }
    func stop() async { stopped = true }
    func latestSample() async -> MotionSample? { stopped ? nil : MotionSample(timestamp: Double(index), accelerationX: 0, accelerationY: 0, accelerationZ: 0) }
    func latestRecord() async -> MotionSampleRecord? {
        guard !stopped else { return nil }
        defer { index += 1 }
        return MotionSampleRecord(monotonicTimestamp: Double(index), attitude: [0, 0, 0, 1], rotationRate: [0, 0, 0])
    }
    func state() async -> MotionServiceState { stopped ? .idle : .running }
    func advance() { index += 1 }
}

private func acceptedPoseBinding(captureID: String, pose: PoseSample?) -> PoseCaptureBinding? {
    guard let pose else { return nil }
    let status = pose.tracking == .normal && pose.hasValidTransform ? "available" : "unavailable"
    return PoseCaptureBinding(captureID: captureID, captureTimestamp: pose.timestamp, aligned: AlignedPose(sample: status == "available" ? pose : nil, delta: 0, status: status))
}

/// Synthetic bi-planar 4:2:0 camera buffer with a caller-defined luma plane (test fixture only).
private func makeLumaPixelBuffer(width: Int, height: Int, format: OSType, luma: (Int, Int) -> UInt8) -> CVPixelBuffer? {
    var created: CVPixelBuffer?
    guard CVPixelBufferCreate(kCFAllocatorDefault, width, height, format, nil, &created) == kCVReturnSuccess, let buffer = created else { return nil }
    guard CVPixelBufferLockBaseAddress(buffer, []) == kCVReturnSuccess else { return nil }
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    guard let base = CVPixelBufferGetBaseAddressOfPlane(buffer, 0) else { return nil }
    let rowBytes = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0)
    let pixels = base.assumingMemoryBound(to: UInt8.self)
    for y in 0..<height { for x in 0..<width { pixels[y * rowBytes + x] = luma(x, y) } }
    return buffer
}

/// Small decodable JPEG used as the fake still's immutable source bytes (test fixture only).
private func makeJPEGFixture(width: Int, height: Int) -> Data? {
    guard let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4, space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue), let image = context.makeImage() else { return nil }
    let data = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(data as CFMutableData, "public.jpeg" as CFString, 1, nil) else { return nil }
    CGImageDestinationAddImage(destination, image, nil)
    return CGImageDestinationFinalize(destination) ? data as Data : nil
}

/// Hot device, low storage and low battery at once: the longest health warning capsule.
private struct WarningDeviceHealthProvider: DeviceHealthProvider {
    func snapshot() -> DeviceHealthSnapshot { DeviceHealthSnapshot(thermal: .serious, availableStorageBytes: 600 * 1024 * 1024, batteryLevel: 0.05, batteryStateAvailable: true) }
}

/// Receives named element frames reported by the hosted ContentView.
@MainActor
private final class LayoutFrameRecorder {
    var frames: [String: CGRect] = [:]
}

/// Mutable AR world identity for object-center tests.
@MainActor
private final class TestARWorld {
    var identity = "world-1"
}

/// Tracking pose with the camera at (x, y, z) in the AR world, identity rotation.
private func orbitPose(_ x: Double, _ y: Double, _ z: Double, timestamp: TimeInterval = 0) -> PoseSample {
    var transform = CoordinateTransform.identity.values
    transform[3] = x
    transform[7] = y
    transform[11] = z
    return PoseSample(timestamp: timestamp, transform: transform, tracking: .normal)
}

private actor CountingStillPhotoBackend: StillPhotoBackend {
    private(set) var requestCount = 0
    func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) {
        requestCount += 1
        return (Data([9, 8, 7]), CaptureDimensions(width: 2, height: 1))
    }
}

private final class TestProductionCameraLifecycle: @unchecked Sendable, ProductionCameraLifecycle {
    var stopAllowed = true
    var state: ProductionCameraLifecycleState = .active
    private(set) var stopCount = 0
    private(set) var restoreCount = 0
    func lifecycleState() async -> ProductionCameraLifecycleState { state }
    func stopAndReleaseForPairing() async -> Bool { stopCount += 1; guard stopAllowed else { return false }; state = .idle; return true }
    func restoreAfterPairing() async { restoreCount += 1; state = .active }
}

private enum FakeProductionTransferError: Error, Sendable, Equatable { case networkFailure }
private final class FakeProductionTransferClient: @unchecked Sendable, ProductionTransferClient {
    var calls: [String] = []
    var lastRequestID: String?
    var statusValue: TransferStatusMessage
    var acknowledgementState: String
    var acknowledgementPackageSHA256: String?
    var transferError: FakeProductionTransferError?
    init(status: TransferStatusMessage, acknowledgementState: String = "receiving", acknowledgementPackageSHA256: String? = nil, transferError: FakeProductionTransferError? = nil) { statusValue = status; self.acknowledgementState = acknowledgementState; self.acknowledgementPackageSHA256 = acknowledgementPackageSHA256; self.transferError = transferError }
    func transfer(_ request: TransferRequest, progress: @escaping @Sendable (TransferStatusMessage) -> Void) async throws -> TransferCompletionAcknowledgement {
        calls.append("transfer"); lastRequestID = request.transferID
        if let transferError { throw transferError }
        let id = request.transferID ?? ""; let status = TransferStatusMessage(transferID: id, confirmedBytes: statusValue.confirmedBytes, totalBytes: statusValue.totalBytes, state: statusValue.state, packageSHA256: statusValue.packageSHA256, nextOffset: statusValue.nextOffset); progress(status)
        return TransferCompletionAcknowledgement(transferID: id, packageSHA256: acknowledgementPackageSHA256 ?? status.packageSHA256, verified: acknowledgementState == "complete", authenticated: acknowledgementState == "complete", state: acknowledgementState)
    }
    func cancel(transferID: String) async throws { calls.append("cancel:\(transferID)") }
    func status(transferID: String) async throws -> TransferStatusMessage { calls.append("status:\(transferID)"); return TransferStatusMessage(transferID: transferID, confirmedBytes: statusValue.confirmedBytes, totalBytes: statusValue.totalBytes, state: statusValue.state, packageSHA256: statusValue.packageSHA256, nextOffset: statusValue.nextOffset) }
}

/// PL-0429 test state shared with @MainActor (hence Sendable) controller closures.
@MainActor private final class RemoteTestBox { var performed: [String] = []; var snapshot: RemoteScanSnapshot? }

private final class StubTransferURLProtocol: URLProtocol {
    nonisolated(unsafe) static var handler: (@Sendable (URLRequest) -> (Int, Data))?
    /// Extra response headers (e.g. the receiver's HTTP `Date`).
    nonisolated(unsafe) static var headers: [String: String] = [:]
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        guard let result = Self.handler?(request), let client else { return }
        let response = HTTPURLResponse(url: request.url!, statusCode: result.0, httpVersion: nil, headerFields: ["Content-Type": "application/json"].merging(Self.headers) { $1 })!
        client.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client.urlProtocol(self, didLoad: result.1)
        client.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
private enum StubTransferResponseHandler {
    static func make(counter: RequestCounter, statusData: Data, acknowledgementData: Data?) -> @Sendable (URLRequest) -> (Int, Data) {
        { request in
            counter.increment()
            return request.url?.path.hasSuffix("/complete") == true
                ? (200, acknowledgementData ?? Data())
                : (200, statusData)
        }
    }
}

private final class RequestCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0
    var value: Int { lock.lock(); defer { lock.unlock() }; return count }
    func increment() { lock.lock(); defer { lock.unlock() }; count += 1 }
}

final class PackLabCaptureTests: XCTestCase {
    func testPL0121SwiftWireModelsMatchSharedGoldenFields() throws {
        let encoder = JSONEncoder()
        func object<T: Encodable>(_ value: T) throws -> [String: Any] { try XCTUnwrap(JSONSerialization.jsonObject(with: encoder.encode(value)) as? [String: Any]) }
        let digest = String(repeating: "a", count: 64)
        XCTAssertEqual(try object(TransferCreateMessage(receiverID: "receiver-1", transferID: "transfer-1", captureID: "capture-1", packageName: "capture.packscan", totalBytes: 8, packageSHA256: digest))["protocol"] as? String, "packlab-transfer")
        XCTAssertEqual(try object(TransferStatusMessage(transferID: "transfer-1", confirmedBytes: 8, totalBytes: 8, state: "receiving", packageSHA256: digest, nextOffset: 8))["next_offset"] as? Int, 8)
        XCTAssertEqual(try object(TransferControlMessage(action: "cancel", transferID: "transfer-1"))["message"] as? String, "cancel")
        XCTAssertEqual(try object(TransferControlMessage(action: "resume", transferID: "transfer-1"))["message"] as? String, "resume")
        XCTAssertEqual(try object(TransferCompletionAcknowledgement(transferID: "transfer-1", packageSHA256: digest, verified: true, authenticated: true, state: "complete"))["verified"] as? Bool, true)
        let errorData = Data("{\"message\":\"error\",\"protocol\":\"packlab-transfer\",\"protocol_version\":\"1\",\"error_code\":\"unpaired\",\"error\":\"authorization is required\"}".utf8)
        let error = try JSONDecoder().decode(TransferErrorEnvelope.self, from: errorData)
        XCTAssertEqual(error.errorCode, "unpaired")
    }

    func testPL0121SwiftConsumesEveryObjectFromTheBundledGoldenFixture() throws {
        let url = try XCTUnwrap(Bundle(for: PackLabCaptureTests.self).url(forResource: "transfer-protocol-v1-golden", withExtension: "json"))
        let fixture = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        let decoder = JSONDecoder(); let encoder = JSONEncoder()
        func object<T: Decodable & Encodable>(_ type: T.Type, _ name: String) throws -> [String: Any] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: encoder.encode(decoder.decode(type, from: try XCTUnwrap(JSONSerialization.data(withJSONObject: fixture[name] as Any))))) as? [String: Any])
        }
        XCTAssertEqual(try object(TransferCreateMessage.self, "create") as NSDictionary, fixture["create"] as? NSDictionary)
        XCTAssertEqual(try object(TransferChunkMessage.self, "chunk") as NSDictionary, fixture["chunk"] as? NSDictionary)
        XCTAssertEqual(try object(TransferStatusMessage.self, "status") as NSDictionary, fixture["status"] as? NSDictionary)
        XCTAssertEqual(try object(TransferControlMessage.self, "cancel") as NSDictionary, fixture["cancel"] as? NSDictionary)
        XCTAssertEqual(try object(TransferControlMessage.self, "resume") as NSDictionary, fixture["resume"] as? NSDictionary)
        XCTAssertEqual(try object(TransferCompletionAcknowledgement.self, "completion") as NSDictionary, fixture["completion"] as? NSDictionary)
        XCTAssertEqual(try object(TransferErrorEnvelope.self, "error") as NSDictionary, fixture["error"] as? NSDictionary)
    }

    func testPL0121SwiftWireDecodingFailsClosedWithTheCorrectProductionType() throws {
        func assertError<T: Decodable>(_ type: T.Type, value: [String: Any], expected: TransferWireError) throws {
            let data = try JSONSerialization.data(withJSONObject: value)
            XCTAssertThrowsError(try JSONDecoder().decode(type, from: data)) { error in XCTAssertEqual(error as? TransferWireError, expected) }
        }
        let digest = String(repeating: "a", count: 64)
        let status: [String: Any] = ["message": "transfer_status", "protocol": "packlab-transfer", "protocol_version": "1", "transfer_id": "t", "confirmed_bytes": 0, "total_bytes": 1, "state": "receiving", "package_sha256": digest, "next_offset": 0]
        let control: [String: Any] = ["message": "cancel", "protocol": "packlab-transfer", "protocol_version": "1", "transfer_id": "t"]
        let completion: [String: Any] = ["message": "completion_acknowledgement", "protocol": "packlab-transfer", "protocol_version": "1", "transfer_id": "t", "package_sha256": digest, "verified": true, "authenticated": true, "state": "complete"]
        let envelope: [String: Any] = ["message": "error", "protocol": "packlab-transfer", "protocol_version": "1", "error_code": "bad_request", "error": "invalid"]
        var unsupportedStatus = status; unsupportedStatus["protocol_version"] = "2"; try assertError(TransferStatusMessage.self, value: unsupportedStatus, expected: .unsupportedVersion)
        var wrongStatus = status; wrongStatus["protocol"] = "other"; try assertError(TransferStatusMessage.self, value: wrongStatus, expected: .malformed)
        var unsupportedControl = control; unsupportedControl["protocol_version"] = "2"; try assertError(TransferControlMessage.self, value: unsupportedControl, expected: .unsupportedVersion)
        var wrongControl = control; wrongControl["protocol"] = "other"; try assertError(TransferControlMessage.self, value: wrongControl, expected: .malformed)
        var unsupportedCompletion = completion; unsupportedCompletion["protocol_version"] = "2"; try assertError(TransferCompletionAcknowledgement.self, value: unsupportedCompletion, expected: .unsupportedVersion)
        var wrongCompletion = completion; wrongCompletion["protocol"] = "other"; try assertError(TransferCompletionAcknowledgement.self, value: wrongCompletion, expected: .malformed)
        var unsupportedEnvelope = envelope; unsupportedEnvelope["protocol_version"] = "2"; try assertError(TransferErrorEnvelope.self, value: unsupportedEnvelope, expected: .unsupportedVersion)
        var wrongEnvelope = envelope; wrongEnvelope["protocol"] = "other"; try assertError(TransferErrorEnvelope.self, value: wrongEnvelope, expected: .malformed)
    }

    @MainActor
    func testPL0126TransferViewModelUsesConfirmedBytesAndRetainsFinalizedSourceOnCancel() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan")
        try Data(repeating: 1, count: 10).write(to: package)
        let share = FinalizedPackScanShare(packageURL: package, packageName: package.lastPathComponent, packageBytes: 10)
        let vm = TransferViewModel()
        vm.prepare(package: share)
        vm.pair(receiverIdentity: "receiver", transferID: "transfer", packageSHA256: String(repeating: "a", count: 64))
        vm.applyReceiverStatus(TransferReceiverStatus(transferID: "transfer", confirmedBytes: 4, totalBytes: 10, verified: false, packageSHA256: String(repeating: "a", count: 64)))
        let confirmedState = vm.state
        XCTAssertEqual(confirmedState?.confirmedBytes, 4)
        XCTAssertEqual(confirmedState?.percentage, 40)
        vm.cancel()
        let cancelledState = vm.state
        XCTAssertEqual(cancelledState?.phase, .cancelled)
        XCTAssertTrue(vm.sourceStillAvailable())
    }

    @MainActor
    func testPL0126TransferViewModelRequiresVerifiedAuthenticatedMatchingCompletion() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".packscan")
        try Data([1]).write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }
        let digest = String(repeating: "b", count: 64)
        let vm = TransferViewModel()
        vm.prepare(package: FinalizedPackScanShare(packageURL: url, packageName: url.lastPathComponent, packageBytes: 1))
        vm.pair(receiverIdentity: "receiver", transferID: "transfer", packageSHA256: digest)
        vm.applyReceiverStatus(TransferReceiverStatus(transferID: "transfer", confirmedBytes: 1, totalBytes: 1, verified: true, packageSHA256: digest))
        vm.applyCompletion(verified: true, authenticated: false, packageSHA256: digest)
        let rejectedState = vm.state
        XCTAssertEqual(rejectedState?.phase, .retryableFailure)
        vm.applyReceiverStatus(TransferReceiverStatus(transferID: "transfer", confirmedBytes: 1, totalBytes: 1, verified: true, packageSHA256: digest))
        vm.applyCompletion(verified: true, authenticated: true, packageSHA256: digest)
        let completedState = vm.state
        XCTAssertEqual(completedState?.phase, .completed)
    }
    func testPL0120ShareEligibilityRequiresExportedPackageAndPreservesSource() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan")
        try Data([1, 2, 3]).write(to: package)
        let record = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path)
        let share = try PackScanShareCoordinator().eligiblePackage(at: package, finalization: record)
        XCTAssertEqual(share.packageName, "capture.packscan")
        XCTAssertTrue(PackScanShareCoordinator().packageStillAvailable(share))
        XCTAssertThrowsError(try PackScanShareCoordinator().eligiblePackage(at: package, finalization: SessionFinalizationRecord(sessionID: "capture", state: .inProgress))) { error in
            XCTAssertEqual(error as? PackScanShareError, .notFinalized)
        }
    }

    func testPL0120ShareEligibilityRejectsMissingOrNonPackscanFiles() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let destination = root.appendingPathComponent("capture.txt")
        let record = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: destination.path)
        XCTAssertThrowsError(try PackScanShareCoordinator().eligiblePackage(at: destination, finalization: record)) { error in
            XCTAssertEqual(error as? PackScanShareError, .missingPackage)
        }
    }
    @MainActor
    func testPL0120ProductionSharePresentationStateCoversCancelCompletionFailureAndReplacement() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan"); try Data([1, 2, 3]).write(to: package)
        let record = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path, packageBytes: 3)
        let coordinator = PackScanSharePresentationCoordinator(); coordinator.prepare(url: package, finalization: record); XCTAssertEqual(coordinator.state, .presenting)
        coordinator.activityFinished(completed: false); XCTAssertEqual(coordinator.state, .cancelled)
        coordinator.prepare(url: package, finalization: record); try Data([9]).write(to: package); coordinator.sourceReplacedOrDeleted(); XCTAssertEqual(coordinator.state, .missingPackage)
        coordinator.presentationFailed(); XCTAssertEqual(coordinator.state, .failed("share_presentation_failed"))
    }
    func testPL0122PairingPersistsMinimumIdentityAndRejectsInvalidOffers() throws {
        let suite = "PackLabTests-\(UUID().uuidString)"; let defaults = try XCTUnwrap(UserDefaults(suiteName: suite)); defer { defaults.removePersistentDomain(forName: suite) }
        let offer = PairingOffer(protocolName: PackLabTransferProtocol.name, protocolVersion: PackLabTransferProtocol.version, receiverInstanceID: "receiver", host: "127.0.0.1", port: 8443, pairingID: "pairing", pairingCode: "ABCD1234", expiresAt: Date().timeIntervalSince1970 + 60, tlsCertificateFingerprint: String(repeating: "a", count: 64))
        let store = ReceiverReconnectIdentityStore(defaults: defaults); try store.save(ReceiverReconnectIdentity(receiverInstanceID: offer.receiverInstanceID, host: offer.host, port: offer.port, tlsCertificateFingerprint: offer.tlsCertificateFingerprint)); XCTAssertEqual(store.load()?.receiverInstanceID, "receiver"); XCTAssertFalse(String(decoding: try XCTUnwrap(defaults.data(forKey: "packlab.receiver.reconnect.identity.v1")), as: UTF8.self).contains("ABCD1234"))
    }

    @MainActor
    func testPL0122ManualQRExpiryMalformedWrongReceiverAndCameraHandbackMatrix() async throws {
        let lifecycle = TestProductionCameraLifecycle()
        let ownership = PairingCameraOwnership(lifecycle: lifecycle)
        let suite = "PackLabPairing-\(UUID().uuidString)"; let defaults = try XCTUnwrap(UserDefaults(suiteName: suite)); defer { defaults.removePersistentDomain(forName: suite) }
        let now = Date(timeIntervalSince1970: 1_000)
        let offer = PairingOffer(protocolName: PackLabTransferProtocol.name, protocolVersion: PackLabTransferProtocol.version, receiverInstanceID: "receiver", host: "127.0.0.1", port: 8443, pairingID: "pairing", pairingCode: "ABCD1234", expiresAt: now.timeIntervalSince1970 + 60, tlsCertificateFingerprint: String(repeating: "a", count: 64))
        let coordinator = PairingCoordinator(cameraOwnership: ownership, identityStore: ReceiverReconnectIdentityStore(defaults: defaults), now: { now })
        _ = try coordinator.accept(offer: offer, receiverInstanceID: "receiver", manualCode: "ABCD-1234")
        XCTAssertEqual(coordinator.restoredIdentity()?.receiverInstanceID, "receiver")
        XCTAssertThrowsError(try coordinator.accept(offer: offer, receiverInstanceID: "other", manualCode: offer.pairingCode)) { XCTAssertEqual($0 as? PairingProtocolError, .wrongReceiver) }
        let expired = PairingOffer(protocolName: offer.protocolName, protocolVersion: offer.protocolVersion, receiverInstanceID: offer.receiverInstanceID, host: offer.host, port: offer.port, pairingID: "expired", pairingCode: offer.pairingCode, expiresAt: 999, tlsCertificateFingerprint: offer.tlsCertificateFingerprint)
        XCTAssertThrowsError(try coordinator.accept(offer: expired, receiverInstanceID: "receiver", manualCode: offer.pairingCode)) { XCTAssertEqual($0 as? PairingProtocolError, .expired) }
        XCTAssertThrowsError(try PairingOffer(data: Data("not-json".utf8)))
        var wrongVersion = try XCTUnwrap(JSONSerialization.jsonObject(with: try offer.payloadData()) as? [String: Any]); wrongVersion["protocol_version"] = "2"
        XCTAssertThrowsError(try PairingOffer(data: JSONSerialization.data(withJSONObject: wrongVersion))) { XCTAssertEqual($0 as? PairingProtocolError, .unsupportedVersion) }
        let captureStarted = await ownership.beginCapture()
        XCTAssertTrue(captureStarted)
        let scanWhileCapturing = await coordinator.beginQRScan()
        XCTAssertFalse(scanWhileCapturing)
        await ownership.endCapture()
        lifecycle.stopAllowed = false
        let deniedScan = await coordinator.beginQRScan()
        XCTAssertFalse(deniedScan)
        lifecycle.stopAllowed = true
        let beganScan = await coordinator.beginQRScan()
        XCTAssertTrue(beganScan)
        let scannerOwner = await ownership.currentOwner()
        XCTAssertEqual(scannerOwner, .pairingScanner)
        await coordinator.finishQRScan()
        let releasedOwner = await ownership.currentOwner()
        XCTAssertEqual(releasedOwner, .idle)
        XCTAssertEqual(lifecycle.stopCount, 2); XCTAssertEqual(lifecycle.restoreCount, 1)
        let idleLifecycle = TestProductionCameraLifecycle(); idleLifecycle.state = .idle; let idleOwnership = PairingCameraOwnership(lifecycle: idleLifecycle); let idleCoordinator = PairingCoordinator(cameraOwnership: idleOwnership, identityStore: ReceiverReconnectIdentityStore(defaults: defaults), now: { now })
        let idleScanStarted = await idleCoordinator.beginQRScan()
        XCTAssertTrue(idleScanStarted)
        XCTAssertEqual(idleLifecycle.stopCount, 0)
        await idleCoordinator.finishQRScan()
        XCTAssertEqual(idleLifecycle.restoreCount, 0)
        let idleOwner = await idleOwnership.currentOwner()
        XCTAssertEqual(idleOwner, .idle)
    }

    @MainActor
    func testPL0124AndPL0126ProductionClientPersistsSameIDCancelRetryAndRestore() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan"); try Data(repeating: 7, count: 10).write(to: package)
        let receiver = ReceiverReconnectIdentity(receiverInstanceID: "receiver", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "a", count: 64))
        let record = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path, packageBytes: 10)
        let request = TransferRequest(source: package, receiver: receiver, transferID: nil, finalization: record)
        let status = TransferStatusMessage(transferID: "transfer-fixed", confirmedBytes: 4, totalBytes: 10, state: "receiving", packageSHA256: SourceIntegrity.digest(Data(repeating: 7, count: 10)), nextOffset: 4)
        let client = FakeProductionTransferClient(status: status)
        let suite = "PackLabSender-\(UUID().uuidString)"; let defaults = try XCTUnwrap(UserDefaults(suiteName: suite)); defer { defaults.removePersistentDomain(forName: suite) }
        let store = SenderTransferIdentityStore(defaults: defaults)
        let vm = TransferViewModel(client: client, store: store)
        await vm.startNetworkTransfer(request)
        let saved = try XCTUnwrap(store.load()); XCTAssertEqual(saved.transferID, client.lastRequestID); let initialState = vm.state; XCTAssertEqual(initialState?.phase, .retryableFailure)
        vm.applyReceiverStatus(TransferReceiverStatus(transferID: saved.transferID, confirmedBytes: 2, totalBytes: 10, verified: false, packageSHA256: status.packageSHA256)); let updatedState = vm.state; XCTAssertEqual(updatedState?.confirmedBytes, 4)
        await vm.cancelNetworkTransfer(); let cancelledState = vm.state; XCTAssertEqual(cancelledState?.phase, .cancelled); XCTAssertNotNil(store.load())
        await vm.retryNetworkTransfer(); XCTAssertEqual(client.lastRequestID, saved.transferID); XCTAssertTrue(client.calls.contains("status:\(saved.transferID)"))
        let restoredClient = FakeProductionTransferClient(status: status)
        let restored = TransferViewModel(client: restoredClient, store: store)
        await restored.restorePersistedTransfer(request)
        XCTAssertEqual(restoredClient.lastRequestID, saved.transferID)
        let restoredState = restored.state
        XCTAssertEqual(restoredState?.receiverIdentity, receiver.receiverInstanceID)
        XCTAssertEqual(restoredState?.confirmedBytes, status.confirmedBytes)
        XCTAssertEqual(restoredState?.phase, .retryableFailure)
        XCTAssertFalse(restoredClient.calls.contains { $0.hasPrefix("transfer:") && !$0.contains(saved.transferID) })
    }

    @MainActor
    func testPL0126FakeProductionClientCoversChecksumRetryTerminalFailureAndVerifiedClear() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true); let package = root.appendingPathComponent("capture.packscan"); let bytes = Data(repeating: 7, count: 4); try bytes.write(to: package); let digest = SourceIntegrity.digest(bytes)
        let receiver = ReceiverReconnectIdentity(receiverInstanceID: "receiver", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "a", count: 64)); let record = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path, packageBytes: bytes.count, packageSHA256: digest); let request = TransferRequest(source: package, receiver: receiver, finalization: record); let status = TransferStatusMessage(transferID: "transfer", confirmedBytes: bytes.count, totalBytes: bytes.count, state: "verified", packageSHA256: digest, nextOffset: bytes.count)
        let retrySuite = "PackLabPL0126Retry-\(UUID().uuidString)"; let retryDefaults = try XCTUnwrap(UserDefaults(suiteName: retrySuite)); defer { retryDefaults.removePersistentDomain(forName: retrySuite) }; let retryStore = SenderTransferIdentityStore(defaults: retryDefaults); let retryClient = FakeProductionTransferClient(status: status, acknowledgementState: "complete", acknowledgementPackageSHA256: String(repeating: "b", count: 64)); let retryVM = TransferViewModel(client: retryClient, store: retryStore); await retryVM.startNetworkTransfer(request); let retryFailureState = retryVM.state; XCTAssertEqual(retryFailureState?.phase, .retryableFailure); XCTAssertNotNil(retryStore.load()); retryClient.acknowledgementPackageSHA256 = digest; await retryVM.retryNetworkTransfer(); let retryCompletedState = retryVM.state; XCTAssertEqual(retryCompletedState?.phase, .completed); XCTAssertNil(retryStore.load())
        let terminalSuite = "PackLabPL0126Terminal-\(UUID().uuidString)"; let terminalDefaults = try XCTUnwrap(UserDefaults(suiteName: terminalSuite)); defer { terminalDefaults.removePersistentDomain(forName: terminalSuite) }; let terminalStore = SenderTransferIdentityStore(defaults: terminalDefaults); let terminalClient = FakeProductionTransferClient(status: status, transferError: .networkFailure); let terminalVM = TransferViewModel(client: terminalClient, store: terminalStore); await terminalVM.startNetworkTransfer(request); let terminalState = terminalVM.state; XCTAssertEqual(terminalState?.phase, .terminalFailure); XCTAssertNotNil(terminalStore.load())
    }

    @MainActor
    func testPL0125CompletionRejectsWrongIdentityAndNonTerminalAckWithoutClearingResume() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan"); try Data([1, 2]).write(to: package)
        let suite = "PackLabCompletion-\(UUID().uuidString)"; let defaults = try XCTUnwrap(UserDefaults(suiteName: suite)); defer { defaults.removePersistentDomain(forName: suite) }
        let store = SenderTransferIdentityStore(defaults: defaults); try store.save(SenderTransferIdentity(transferID: "transfer", packageSHA256: SourceIntegrity.digest(Data([1, 2])), receiverInstanceID: "receiver"))
        let vm = TransferViewModel(store: store); vm.prepare(package: FinalizedPackScanShare(packageURL: package, packageName: package.lastPathComponent, packageBytes: 2)); vm.pair(receiverIdentity: "receiver", transferID: "transfer", packageSHA256: SourceIntegrity.digest(Data([1, 2]))); vm.applyReceiverStatus(TransferReceiverStatus(transferID: "transfer", confirmedBytes: 2, totalBytes: 2, verified: true, packageSHA256: SourceIntegrity.digest(Data([1, 2]))))
        vm.applyCompletion(TransferCompletionAcknowledgement(transferID: "other", packageSHA256: SourceIntegrity.digest(Data([1, 2])), verified: true, authenticated: true, state: "complete")); let wrongIdentityState = vm.state; XCTAssertEqual(wrongIdentityState?.phase, .retryableFailure); XCTAssertNotNil(store.load())
        vm.applyCompletion(TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: SourceIntegrity.digest(Data([1, 2])), verified: true, authenticated: true, state: "receiving")); let nonterminalState = vm.state; XCTAssertEqual(nonterminalState?.phase, .retryableFailure); XCTAssertNotNil(store.load())
    }

    @MainActor
    func testPL0125URLSessionProductionClientAckAndDeclaredDigestMatrix() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let package = root.appendingPathComponent("capture.packscan"); let bytes = Data([1, 2, 3]); try bytes.write(to: package); let digest = SourceIntegrity.digest(bytes)
        let receiver = ReceiverReconnectIdentity(receiverInstanceID: "receiver", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "a", count: 64)); let finalization = SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path, packageBytes: bytes.count, packageSHA256: digest); let request = TransferRequest(source: package, receiver: receiver, transferID: "transfer", finalization: finalization)
        let statusData = try JSONEncoder().encode(TransferStatusMessage(transferID: "transfer", confirmedBytes: bytes.count, totalBytes: bytes.count, state: "verified", packageSHA256: digest, nextOffset: bytes.count))
        func client(for acknowledgement: TransferCompletionAcknowledgement, counter: RequestCounter) -> URLSessionTransferClient {
            let configuration = URLSessionConfiguration.ephemeral; configuration.protocolClasses = [StubTransferURLProtocol.self]; StubTransferURLProtocol.handler = StubTransferResponseHandler.make(counter: counter, statusData: statusData, acknowledgementData: try? JSONEncoder().encode(acknowledgement))
            return URLSessionTransferClient(identity: receiver, session: URLSession(configuration: configuration))
        }
        let good = TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: digest, verified: true, authenticated: true, state: "complete")
        let successfulCounter = RequestCounter(); let successful = client(for: good, counter: successfulCounter); let actual = try await successful.transfer(request, progress: { _ in }); XCTAssertEqual(actual, good); XCTAssertGreaterThan(successfulCounter.value, 0)
        let rejected = [
            TransferCompletionAcknowledgement(transferID: "other", packageSHA256: digest, verified: true, authenticated: true, state: "complete"),
            TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: String(repeating: "b", count: 64), verified: true, authenticated: true, state: "complete"),
            TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: digest, verified: true, authenticated: false, state: "complete"),
            TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: digest, verified: false, authenticated: true, state: "complete"),
            TransferCompletionAcknowledgement(transferID: "transfer", packageSHA256: digest, verified: true, authenticated: true, state: "receiving"),
        ]
        for acknowledgement in rejected {
            let rejectedCounter = RequestCounter(); let rejecting = client(for: acknowledgement, counter: rejectedCounter)
            do { _ = try await rejecting.transfer(request, progress: { _ in }); XCTFail("invalid acknowledgement must be rejected") } catch { XCTAssertEqual(error as? URLSessionTransferError, .notVerified) }
            XCTAssertGreaterThan(rejectedCounter.value, 0)
        }
        let mismatchCounter = RequestCounter(); let mismatch = client(for: good, counter: mismatchCounter); let wrongDeclaration = TransferRequest(source: package, receiver: receiver, transferID: "transfer", finalization: SessionFinalizationRecord(sessionID: "capture", state: .exported, packagePath: package.path, packageBytes: bytes.count, packageSHA256: String(repeating: "c", count: 64)))
        do { _ = try await mismatch.transfer(wrongDeclaration, progress: { _ in }); XCTFail("wrong declared digest must fail before network") } catch { XCTAssertEqual(error as? URLSessionTransferError, .sourceDigestMismatch) }; XCTAssertEqual(mismatchCounter.value, 0)

        let suite = "PackLabPL0125-\(UUID().uuidString)"; let defaults = try XCTUnwrap(UserDefaults(suiteName: suite)); defer { defaults.removePersistentDomain(forName: suite) }; let store = SenderTransferIdentityStore(defaults: defaults); try store.save(SenderTransferIdentity(transferID: "transfer", packageSHA256: digest, receiverInstanceID: receiver.receiverInstanceID)); let vm = TransferViewModel(store: store); vm.prepare(package: FinalizedPackScanShare(packageURL: package, packageName: package.lastPathComponent, packageBytes: bytes.count)); vm.pair(receiverIdentity: receiver.receiverInstanceID, transferID: "transfer", packageSHA256: digest); vm.applyReceiverStatus(TransferReceiverStatus(transferID: "transfer", confirmedBytes: bytes.count, totalBytes: bytes.count, verified: true, packageSHA256: digest)); vm.applyCompletion(rejected[1]); let rejectedPhase = vm.state?.phase; XCTAssertEqual(rejectedPhase, .retryableFailure); XCTAssertNotNil(store.load()); vm.applyCompletion(good); let completedPhase = vm.state?.phase; XCTAssertEqual(completedPhase, .completed); XCTAssertNil(store.load())
    }
    func testPreviewLifecyclePolicyIsIdempotent() {
        var policy = PreviewLifecyclePolicy()
        XCTAssertTrue(policy.startIfNeeded())
        XCTAssertFalse(policy.startIfNeeded())
        policy.attach()
        policy.attach()
        XCTAssertEqual(policy.attachmentCount, 2)
        XCTAssertTrue(policy.stopIfNeeded())
        XCTAssertFalse(policy.stopIfNeeded())
        policy.detach()
        policy.detach()
        policy.detach()
        XCTAssertEqual(policy.attachmentCount, 0)
    }

    func testMainRearWideSelectionRejectsFrontAndUnsupportedLenses() {
        let candidates = [
            CameraDeviceDescriptor(position: .front, kind: .wideAngle, stableID: "front"),
            CameraDeviceDescriptor(position: .back, kind: .ultraWide, stableID: "ultra"),
            CameraDeviceDescriptor(position: .back, kind: .wideAngle, stableID: "main")
        ]
        XCTAssertEqual(
            CameraDeviceSelector.selectMainRearWide(from: candidates),
            .selected(CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle))
        )
        XCTAssertEqual(CameraDeviceSelector.selectMainRearWide(from: []), .unavailable)
        XCTAssertEqual(
            CameraDeviceSelector.selectMainRearWide(from: [candidates[1]]),
            .unsupported
        )
    }

    func testMainRearWideSelectionIsExplicitlyAmbiguous() {
        let candidates = [
            CameraDeviceDescriptor(position: .back, kind: .wideAngle, stableID: "a"),
            CameraDeviceDescriptor(position: .back, kind: .wideAngle, stableID: "b")
        ]
        XCTAssertEqual(CameraDeviceSelector.selectMainRearWide(from: candidates), .ambiguous(candidates))
    }

    func testHighResolutionCaptureRejectsOverlappingRequestsAndInvalidSource() async {
        struct Backend: StillPhotoBackend {
            let bytes: Data
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) {
                try await Task.sleep(for: .milliseconds(10))
                return (bytes, CaptureDimensions(width: 4000, height: 3000))
            }
        }
        let service = HighResolutionStillCaptureService(backend: Backend(bytes: Data([1, 2, 3])))
        async let first = service.capture(captureID: "one")
        let second = await service.capture(captureID: "two")
        let firstResult = await first
        XCTAssertTrue([firstResult, second].contains { if case .accepted = $0 { true } else { false } })
        XCTAssertTrue([firstResult, second].contains { if case .rejected("capture_in_flight") = $0 { true } else { false } })
    }

    func testStillCaptureLifecycleCompletesExactlyOnceAndRejectsDuplicates() {
        var lifecycle = StillCaptureLifecycle()
        XCTAssertTrue(lifecycle.begin())
        XCTAssertFalse(lifecycle.begin())
        XCTAssertTrue(lifecycle.complete(success: true))
        XCTAssertFalse(lifecycle.complete(success: false))
        XCTAssertEqual(lifecycle.state, .accepted)
        lifecycle.reset()
        XCTAssertTrue(lifecycle.begin())
        XCTAssertTrue(lifecycle.complete(success: false))
        XCTAssertEqual(lifecycle.state, .failed)
    }

    func testOriginalSourceIntegrityPreservesBytesDimensionsAndSeparateDerivativePath() throws {
        let bytes = Data([10, 20, 30])
        let dimensions = CaptureDimensions(width: 4000, height: 3000)
        let record = OriginalSourceRecord(
            captureID: "capture-1", filename: "IMG_0001.HEIC", dimensions: dimensions,
            orientation: "landscape", sha256: SourceIntegrity.digest(bytes), metadataBytes: Data([99])
        )
        XCTAssertNoThrow(try SourceIntegrity.validate(record: record, bytes: bytes, dimensions: dimensions))
        XCTAssertEqual(SourceIntegrity.derivativePath(for: record), "previews/capture-1-thumbnail.jpg")
        XCTAssertThrowsError(try SourceIntegrity.validate(record: record, bytes: Data([0]), dimensions: dimensions)) { error in
            XCTAssertEqual(error as? SourceIntegrityError, .digestMismatch)
        }
        XCTAssertThrowsError(try SourceIntegrity.validate(record: record, bytes: bytes, dimensions: CaptureDimensions(width: 1, height: 1))) { error in
            XCTAssertEqual(error as? SourceIntegrityError, .dimensionMismatch)
        }
    }

    func testOriginalSourceStorePersistsImmutableBytesAndRecord() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let bytes = Data([4, 5, 6])
        let record = OriginalSourceRecord(captureID: "capture-1", filename: "capture-1.heic", dimensions: CaptureDimensions(width: 4, height: 3), orientation: "portrait", sha256: SourceIntegrity.digest(bytes))
        let store = OriginalSourceStore(root: root)
        let url = try await store.persist(record: record, bytes: bytes)
        XCTAssertEqual(try Data(contentsOf: url), bytes)
        let loadedRecord = try await store.load(recordID: "capture-1")
        XCTAssertEqual(loadedRecord, record)
        let repeatURL = try await store.persist(record: record, bytes: bytes)
        XCTAssertEqual(repeatURL, url)
        do {
            _ = try await store.persist(record: record, bytes: Data([9]))
            XCTFail("mismatched source must be rejected")
        } catch {
            XCTAssertEqual(error as? SourceIntegrityError, .digestMismatch)
        }
    }

    func testFocusPolicyRequiresCapabilityBeforeLock() {
        var policy = FocusPolicy()
        XCTAssertEqual(policy.begin(capabilities: FocusCapabilities(point: false, lock: true)), .unavailable)
        XCTAssertEqual(policy.lock(capabilities: FocusCapabilities(point: true, lock: true)), .failed)
        XCTAssertEqual(policy.begin(capabilities: FocusCapabilities(point: true, lock: true)), .focusing)
        XCTAssertEqual(policy.stabilize(), .continuous)
        XCTAssertEqual(policy.lock(capabilities: FocusCapabilities(point: true, lock: true)), .locked)
    }

    func testExposurePolicyClampsBiasAndGatesLock() {
        var policy = ExposurePolicy()
        XCTAssertEqual(policy.meter(capabilities: ExposureCapabilities(minBias: -2, maxBias: 2, lock: true), requestedBias: 9), .metering)
        XCTAssertEqual(policy.targetBias, 2)
        XCTAssertEqual(policy.lock(capabilities: ExposureCapabilities(minBias: -2, maxBias: 2, lock: true)), .locked)
        var unsupported = ExposurePolicy()
        XCTAssertEqual(unsupported.lock(capabilities: ExposureCapabilities(minBias: -1, maxBias: 1, lock: false)), .failed)
    }

    func testExposureCaptureBindingRequiresFiniteReadingAndUsesIntegerISO() throws {
        var binding = try ExposureCaptureBinding(reading: ExposureCaptureReading(exposureSeconds: 0.01, iso: 400, bias: 0))
        XCTAssertEqual(binding.reading.iso, 400)
        XCTAssertEqual(binding.state, .metering)
        binding.lock()
        XCTAssertEqual(binding.state, .locked)
        XCTAssertThrowsError(try ExposureCaptureBinding(reading: ExposureCaptureReading(exposureSeconds: .nan, iso: 400, bias: 0))) { error in
            XCTAssertEqual(error as? ExposureCaptureBindingError, .invalidReading)
        }
    }

    func testWhiteBalancePolicyDoesNotInventTemperature() {
        var policy = WhiteBalancePolicy()
        XCTAssertEqual(policy.stabilize(capabilities: WhiteBalanceCapabilities(continuous: true, lock: true)), .stabilizing)
        XCTAssertNil(policy.temperatureKelvin)
        XCTAssertEqual(policy.lock(capabilities: WhiteBalanceCapabilities(continuous: true, lock: true)), .locked)
        var unavailable = WhiteBalancePolicy()
        XCTAssertEqual(unavailable.stabilize(capabilities: WhiteBalanceCapabilities(continuous: false, lock: false), reportedKelvin: 5000), .unavailable)
        XCTAssertNil(unavailable.temperatureKelvin)
    }

    func testWhiteBalanceCaptureBindingRequiresObservedTemperature() throws {
        var binding = try WhiteBalanceCaptureBinding(reading: WhiteBalanceCaptureReading(temperatureKelvin: 5200))
        XCTAssertEqual(binding.state, .stabilizing)
        XCTAssertTrue(binding.reading.isValid)
        binding.lock()
        XCTAssertEqual(binding.state, .locked)
        XCTAssertThrowsError(try WhiteBalanceCaptureBinding(reading: WhiteBalanceCaptureReading(temperatureKelvin: .infinity))) { error in
            XCTAssertEqual(error as? WhiteBalanceCaptureBindingError, .invalidReading)
        }
    }

    func testCameraControlModelRetainsSelectedLensAndIndependentStates() {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        var model = CameraCaptureControlModel(lens: lens)
        model.setFocus(.continuous)
        model.setExposure(.metering)
        model.setWhiteBalance(.stabilizing)
        XCTAssertEqual(model.state.lens, lens)
        XCTAssertEqual(model.state.focus, .continuous)
        XCTAssertEqual(model.state.exposure, .metering)
        XCTAssertEqual(model.state.whiteBalance, .stabilizing)
    }

    func testPhotoMetadataBindingFailsClosedForMismatchedSource() throws {
        let bytes = Data([1, 2, 3])
        let dims = CaptureDimensions(width: 12, height: 8)
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let source = OriginalSourceRecord(captureID: "p1", filename: "p1.heic", dimensions: dims, orientation: "portrait", sha256: SourceIntegrity.digest(bytes))
        let metadata = PhotoCaptureMetadata(photoID: "p1", imagePath: "images/p1.heic", sequence: 0, originalFilename: "p1.heic", pixelDimensions: dims, orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date(timeIntervalSince1970: 0))
        XCTAssertNoThrow(try PhotoMetadataBinding.validate(metadata: metadata, source: source, bytes: bytes))
        XCTAssertThrowsError(try PhotoMetadataBinding.validate(metadata: metadata, source: source, bytes: Data([9]))) { error in
            XCTAssertEqual(error as? PhotoMetadataBindingError, .digestMismatch)
        }
        let wrong = PhotoCaptureMetadata(photoID: "other", imagePath: metadata.imagePath, sequence: 0, originalFilename: metadata.originalFilename, pixelDimensions: dims, orientation: "portrait", lensIdentity: lens, focalLengthMM: metadata.focalLengthMM, exposureSeconds: metadata.exposureSeconds, iso: metadata.iso, whiteBalanceKelvin: metadata.whiteBalanceKelvin, captureTimestamp: metadata.captureTimestamp)
        XCTAssertThrowsError(try PhotoMetadataBinding.validate(metadata: wrong, source: source, bytes: bytes)) { error in
            XCTAssertEqual(error as? PhotoMetadataBindingError, .idMismatch)
        }
    }

    func testPackScanPhotoWireUsesStrictSnakeCaseAndIntegerISO() throws {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let metadata = PhotoCaptureMetadata(photoID: "p1", imagePath: "images/p1.heic", sequence: 0, originalFilename: "p1.heic", pixelDimensions: CaptureDimensions(width: 10, height: 8), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .available, value: 26, unit: "mm", source: "device_api"), exposureSeconds: SourceMeasurement(status: .estimated, value: 0.01, unit: "s", source: "derived"), iso: SourceMeasurement(status: .available, value: 400, unit: "iso", source: "exif"), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date(timeIntervalSince1970: 0))
        let wire = try PackScanPhotoMetadataWire.from(metadata)
        let data = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [wire]))
        let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        let photos = try XCTUnwrap(object["photos"] as? [[String: Any]])
        XCTAssertEqual(object["schema_version"] as? String, "1.0.0")
        XCTAssertEqual(photos[0]["photo_id"] as? String, "p1")
        XCTAssertNil(photos[0]["lensIdentity"])
        XCTAssertEqual((photos[0]["iso"] as? [String: Any])?["value"] as? Int, 400)
        XCTAssertEqual((photos[0]["orientation"] as? [String: Any])?["value"] as? String, "portrait")
    }

    func testAcceptedPhotoMetadataStoreAtomicallyBindsSourceAndWireMetadata() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let bytes = Data([7, 8, 9])
        let dimensions = CaptureDimensions(width: 10, height: 8)
        let source = OriginalSourceRecord(captureID: "p1", filename: "p1.heic", dimensions: dimensions, orientation: "portrait", sha256: SourceIntegrity.digest(bytes))
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let metadata = PhotoCaptureMetadata(photoID: "p1", imagePath: "images/p1.heic", sequence: 0, originalFilename: "p1.heic", pixelDimensions: dimensions, orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date(timeIntervalSince1970: 0))
        let store = AcceptedPhotoMetadataStore(sourceRoot: root.appendingPathComponent("images"), metadataURL: root.appendingPathComponent("metadata/photos.json"))
        try await store.persist(metadata: metadata, source: source, bytes: bytes)
        let encoded = try Data(contentsOf: root.appendingPathComponent("metadata/photos.json"))
        let document = try JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: encoded)
        XCTAssertEqual(document.photos.map(\.photoID), ["p1"])
        do {
            try await store.persist(metadata: metadata, source: source, bytes: bytes)
            XCTFail("duplicate photo must be rejected")
        } catch { XCTAssertEqual(error as? AcceptedPhotoPersistenceError, .duplicatePhoto) }
    }

    func testCameraRecoveryIsIdempotentAndBounded() {
        var machine = CameraRecoveryMachine()
        XCTAssertEqual(machine.apply(.requestStart), .starting)
        XCTAssertEqual(machine.apply(.started), .running)
        XCTAssertEqual(machine.apply(.interrupted), .interrupted)
        XCTAssertEqual(machine.apply(.interruptionEnded), .restarting)
        XCTAssertEqual(machine.apply(.restartFailed), .restarting)
        XCTAssertEqual(machine.apply(.restartFailed), .restarting)
        XCTAssertEqual(machine.apply(.restartFailed), .failed)
        XCTAssertFalse(machine.userMessage.isEmpty)
        XCTAssertEqual(machine.apply(.stop), .idle)
    }

    func testCameraRecoveryBoundsAnUnendedInterruptionAndKeepsLateRecovery() {
        var machine = CameraRecoveryMachine()
        machine.apply(.requestStart); machine.apply(.started)
        XCTAssertEqual(machine.apply(.interruptionTimedOut), .running)
        XCTAssertEqual(machine.apply(.interrupted), .interrupted)
        XCTAssertTrue(machine.userMessage.hasPrefix("Camera interrupted"))
        XCTAssertEqual(machine.apply(.interruptionTimedOut), .blocked)
        XCTAssertTrue(machine.userMessage.contains("Retry camera"))
        XCTAssertFalse(machine.userMessage.contains("Reconnecting"))
        XCTAssertEqual(machine.apply(.interruptionEnded), .restarting)
        XCTAssertEqual(machine.apply(.restartSucceeded), .running)
        XCTAssertEqual(machine.apply(.retry), .running)
        machine.apply(.interrupted); machine.apply(.interruptionTimedOut)
        XCTAssertEqual(machine.apply(.retry), .restarting)
        XCTAssertEqual(machine.apply(.runtimeError), .restarting)
        XCTAssertEqual(machine.apply(.runtimeError), .restarting)
        XCTAssertEqual(machine.apply(.runtimeError), .failed)
        XCTAssertEqual(machine.apply(.retry), .restarting)
        XCTAssertEqual(machine.retryCount, 0)
        var model = CameraRecoveryIntegrationModel()
        model.signal(.started); model.signal(.interruption); model.signal(.interruptionTimedOut)
        XCTAssertEqual(model.machine.state, .blocked)
        XCTAssertFalse(model.beginCapture(id: "blocked"))
        model.signal(.retry)
        XCTAssertEqual(model.machine.state, .restarting)
    }

    @MainActor
    func testARSessionStillBackendTakesBytesTimestampAndPoseFromTheSameFrame() async throws {
        @MainActor final class Source: ARHighResolutionFrameSource {
            var frames: [Result<ARCapturedStillFrame, Error>] = []
            var calls = 0
            func captureHighResolutionStill() async throws -> ARCapturedStillFrame { calls += 1; return try frames.removeFirst().get() }
        }
        let transform = CoordinateTransform.translation(x: 0.1, y: 0.2, z: -0.3).values
        let intrinsics: [Double] = [1500, 0, 960, 0, 1500, 720, 0, 0, 1]
        let dimensions = CaptureDimensions(width: 1920, height: 1440)
        let frame = ARCapturedStillFrame(bytes: Data([1, 2, 3]), dimensions: dimensions, timestamp: 42.5, transform: transform, intrinsics: intrinsics, tracking: .normal)
        let empty = ARCapturedStillFrame(bytes: Data(), dimensions: dimensions, timestamp: 43, transform: transform, intrinsics: intrinsics, tracking: .normal)
        let source = Source()
        source.frames = [.success(frame), .failure(CameraServiceError.failed("camera_interrupted")), .success(empty)]
        var poses = PoseBuffer(capacity: 8)
        let backend = ARSessionStillCaptureBackend(source: source, recordPose: { poses.append($0) })
        let service = HighResolutionStillCaptureService(backend: backend)
        guard case .accepted(let still) = await service.capture(captureID: "c1") else { return XCTFail("expected an accepted still") }
        XCTAssertEqual(still.sourceBytes, Data([1, 2, 3]))
        XCTAssertEqual(still.dimensions, dimensions)
        XCTAssertEqual(still.monotonicTimestamp, 42.5)
        XCTAssertEqual(backend.lastCapture?.intrinsics, intrinsics)
        let binding = poses.bind(captureID: "c1", timestamp: 42.5)
        XCTAssertEqual(binding.aligned.status, "available")
        XCTAssertEqual(binding.aligned.delta, 0)
        XCTAssertEqual(binding.aligned.sample?.transform, transform)
        do { _ = try await backend.requestOriginalStill(); XCTFail("interrupted capture must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("camera_interrupted")) }
        XCTAssertNil(backend.lastCapture)
        let missingTimestamp = await backend.lastCaptureMonotonicTimestamp()
        XCTAssertNil(missingTimestamp)
        do { _ = try await backend.requestOriginalStill(); XCTFail("empty frame must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("photo_data_or_dimensions_missing")) }
        XCTAssertEqual(poses.samples.count, 1)
        XCTAssertEqual(source.calls, 3)
    }

    func testCameraRecoveryCancelsOnlyInFlightAndPreservesAcceptedCaptures() {
        var model = CameraRecoveryIntegrationModel()
        XCTAssertTrue(model.beginCapture(id: "accepted"))
        model.acceptCapture()
        XCTAssertTrue(model.beginCapture(id: "in-flight"))
        model.signal(.interruption)
        XCTAssertEqual(model.acceptedCaptureIDs, ["accepted"])
        XCTAssertNil(model.inFlightCaptureID)
        XCTAssertEqual(model.machine.state, .interrupted)
        XCTAssertFalse(model.beginCapture(id: "next"))
    }

    func testDeviceHealthPolicyUsesConservativeHardStops() {
        let warning = DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .fair, availableStorageBytes: 500_000_000, batteryLevel: 0.5, batteryStateAvailable: true))
        XCTAssertEqual(warning.severity, .warning)
        let stop = DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .critical, availableStorageBytes: 100, batteryLevel: 0.02, batteryStateAvailable: true))
        XCTAssertEqual(stop.severity, .hardStop)
        let unavailable = DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .unavailable, availableStorageBytes: nil, batteryLevel: nil, batteryStateAvailable: false))
        XCTAssertEqual(unavailable.severity, .normal)
    }

    func testDeviceHealthGateDistinguishesWarningHardStopAndUnavailable() {
        let warning = DeviceHealthCaptureGate.evaluate(DeviceHealthSnapshot(thermal: .fair, availableStorageBytes: 500_000_000, batteryLevel: 0.5, batteryStateAvailable: true))
        let stop = DeviceHealthCaptureGate.evaluate(DeviceHealthSnapshot(thermal: .critical, availableStorageBytes: 10, batteryLevel: 0.02, batteryStateAvailable: true))
        let unavailable = DeviceHealthCaptureGate.evaluate(UnavailableDeviceHealthProvider().snapshot())
        XCTAssertTrue(warning.allowsCapture)
        XCTAssertFalse(stop.allowsCapture)
        XCTAssertTrue(unavailable.allowsCapture)
    }

    func testTrackingLifecycleIsUnavailableUntilRecovered() {
        var policy = ARTrackingLifecyclePolicy()
        XCTAssertFalse(policy.snapshot.poseEvidenceEligible)
        policy.started()
        XCTAssertEqual(policy.snapshot.quality, .limited)
        policy.normal()
        XCTAssertTrue(policy.snapshot.poseEvidenceEligible)
        let oldEpoch = policy.epoch
        policy.reset()
        XCTAssertEqual(policy.epoch, oldEpoch + 1)
        XCTAssertFalse(policy.snapshot.poseEvidenceEligible)
        policy.recovered()
        XCTAssertTrue(policy.snapshot.poseEvidenceEligible)
    }

    func testPoseAlignmentRejectsMissingStaleAndUnavailableSamples() {
        let sample = PoseSample(timestamp: 10, transform: Array(repeating: 0, count: 16), tracking: .normal)
        XCTAssertEqual(PoseAligner.nearest(to: 10.05, samples: [sample]).status, "available")
        XCTAssertEqual(PoseAligner.nearest(to: 11, samples: [sample]).status, "stale")
        XCTAssertEqual(PoseAligner.nearest(to: 10, samples: []).status, "unavailable")
        let unavailable = PoseSample(timestamp: 10, transform: Array(repeating: 0, count: 16), tracking: .unavailable)
        XCTAssertEqual(PoseAligner.nearest(to: 10, samples: [unavailable]).status, "unavailable")
    }

    func testPoseBufferSortsOutOfOrderSamplesAndBindsExactBoundaryButRejectsInvalidTransform() {
        var buffer = PoseBuffer(capacity: 3)
        buffer.append(PoseSample(timestamp: 10.1, transform: CoordinateTransform.identity.values, tracking: .normal))
        buffer.append(PoseSample(timestamp: 10.0, transform: CoordinateTransform.identity.values, tracking: .normal))
        XCTAssertEqual(buffer.samples.map(\.timestamp), [10.0, 10.1])
        XCTAssertEqual(buffer.bind(captureID: "p1", timestamp: 10.1, tolerance: 0.1).aligned.status, "available")
        buffer.append(PoseSample(timestamp: 10.2, transform: [1, 2], tracking: .normal))
        XCTAssertEqual(buffer.bind(captureID: "p2", timestamp: 10.2).aligned.status, "invalid_transform")
    }

    func testMotionBufferIsBoundedAndTimestampAligned() {
        var buffer = MotionBuffer(capacity: 2)
        for index in 0..<3 { buffer.append(MotionSampleRecord(monotonicTimestamp: Double(index), attitude: [0,0,0,1], rotationRate: [0,0,0])) }
        XCTAssertEqual(buffer.samples.count, 2)
        XCTAssertNotNil(buffer.nearest(to: 2.05))
        XCTAssertNil(buffer.nearest(to: 0))
    }

    func testMotionCaptureBindingReportsAvailableStaleAndInvalidProviderData() {
        var buffer = MotionBuffer(capacity: 3)
        buffer.append(MotionSampleRecord(monotonicTimestamp: 2, attitude: [0, 0, 0, 1], rotationRate: [0, 0, 0]))
        buffer.append(MotionSampleRecord(monotonicTimestamp: 1, attitude: [0, 0, 0, 1], rotationRate: [0, 0, 0]))
        buffer.append(MotionSampleRecord(monotonicTimestamp: 3, attitude: [0, 0], rotationRate: [0]))
        XCTAssertEqual(MotionAligner.bind(captureID: "p1", timestamp: 2.05, buffer: buffer).status, "available")
        XCTAssertEqual(MotionAligner.bind(captureID: "p2", timestamp: 4, buffer: buffer).status, "stale")
        XCTAssertEqual(MotionAligner.bind(captureID: "p3", timestamp: 2, buffer: MotionBuffer()).status, "unavailable")
    }

    func testCoordinateContractPreservesIdentityAndComposition() {
        XCTAssertEqual(PackScanCoordinateContract.appLocalToPackScan(.identity), .identity)
        XCTAssertEqual(CoordinateTransform.identity.multiplied(by: .identity), .identity)
        XCTAssertTrue(CoordinateTransform.identity.isFinite)
        XCTAssertEqual(PackScanCoordinateContract.units, "metres")
    }

    func testCoordinateMathCoversTranslationRotationsInverseAndFailClosedInvalidInput() throws {
        let translation = CoordinateTransform.translation(x: 2, y: -3, z: 4)
        let composed = try translation.validatedMultiplying(by: CoordinateTransform.rotationZ(.pi / 2))
        let inverse = try composed.inverted()
        let roundTrip = try composed.validatedMultiplying(by: inverse)
        XCTAssertTrue(zip(roundTrip.values, CoordinateTransform.identity.values).allSatisfy { abs($0.0 - $0.1) < 1e-9 })
        XCTAssertEqual(CoordinateTransform.rotationX(.pi / 2).values.count, 16)
        XCTAssertEqual(CoordinateTransform.rotationY(.pi / 2).values.count, 16)
        XCTAssertEqual(CoordinateTransform.rotationZ(.pi / 2).values.count, 16)
        XCTAssertFalse(CoordinateTransform(values: [1, 2]).multiplied(by: .identity).isFinite)
        XCTAssertThrowsError(try CoordinateTransform(values: [1, .infinity]).inverted()) { error in XCTAssertEqual(error as? CoordinateTransformError, .invalidShapeOrValue) }
        XCTAssertNoThrow(try PackScanCoordinateContract.validate(translation))
    }

    func testTrackingClassifierGatesPoseEvidenceDuringFlapping() {
        XCTAssertTrue(TrackingQualityClassifier.classify(state: .normal).poseEvidenceEligible)
        XCTAssertFalse(TrackingQualityClassifier.classify(state: .limited, limitation: .insufficientFeatures).poseEvidenceEligible)
        XCTAssertFalse(TrackingQualityClassifier.classify(state: .recovering).poseEvidenceEligible)
        XCTAssertTrue(TrackingQualityClassifier.classify(state: .normal).poseEvidenceEligible)
    }

    func testTrackingRecoveryRequiresStableNormalFramesAndRetainsDiagnostics() {
        var policy = TrackingRecoveryPolicy(requiredStableNormalFrames: 2)
        XCTAssertFalse(policy.update(state: .normal).poseEvidenceEligible)
        XCTAssertFalse(policy.update(state: .limited, limitation: .insufficientFeatures).poseEvidenceEligible)
        XCTAssertFalse(policy.update(state: .normal).poseEvidenceEligible)
        XCTAssertTrue(policy.update(state: .normal).poseEvidenceEligible)
        XCTAssertEqual(policy.diagnostics.count, 4)
        XCTAssertTrue(TrackingWarningViewModel(snapshot: policy.snapshot).isVisible == false)
        XCTAssertTrue(TrackingWarningViewModel(snapshot: TrackingQualityClassifier.classify(state: .recovering)).isVisible)
    }

    func testResetCreatesEpochAndNeverMixesPoseSegments() {
        var coordinator = SessionEpochCoordinator()
        coordinator.reset(reason: .trackingDegraded)
        XCTAssertEqual(coordinator.epoch, 1)
        XCTAssertFalse(coordinator.accepts(poseEpoch: 0))
        XCTAssertFalse(coordinator.accepts(poseEpoch: 1))
        coordinator.recovered()
        XCTAssertTrue(coordinator.accepts(poseEpoch: 1))
        coordinator.reset(reason: .userRequested)
        XCTAssertFalse(coordinator.accepts(poseEpoch: 1))
    }

    func testResetOrchestrationRetainsAcceptedCapturesAndRecordsReasons() {
        var model = ResetOrchestrationModel()
        model.retainAcceptedCapture("accepted")
        model.reset(reason: .trackingDegraded)
        XCTAssertEqual(model.acceptedCaptureIDs, ["accepted"])
        XCTAssertFalse(model.accepts(poseEpoch: 0))
        XCTAssertEqual(model.diagnostics.map(\.reason), [.trackingDegraded])
        model.recovered()
        XCTAssertTrue(model.accepts(poseEpoch: 1))
        model.reset(reason: .userRequested)
        XCTAssertEqual(model.epochCoordinator.epoch, 2)
    }

    func testPoseOverlayLabelsUnavailableDataAndCanBeDisabled() {
        let unavailable = PoseOverlayModel.make(visible: true, tracking: TrackingSnapshot(quality: .unavailable, poseEvidenceEligible: false), epoch: 2, pose: nil)
        XCTAssertTrue(unavailable.lines.contains("Pose: unavailable"))
        XCTAssertFalse(PoseOverlayModel.make(visible: false, tracking: unavailableSnapshot(), epoch: 0, pose: nil).visible)
    }

    func testPoseOverlayFormatsLiveOrientationAndTrackingStatesWithoutInventingData() {
        let pose = PoseSample(timestamp: 4, transform: CoordinateTransform.identity.values, tracking: .normal)
        let motion = MotionSampleRecord(monotonicTimestamp: 4, attitude: [0, 0, 0, 1], rotationRate: [0, 0, 0])
        let normal = PoseOverlayModel.make(visible: true, tracking: TrackingQualityClassifier.classify(state: .normal), epoch: 3, pose: pose, motion: motion)
        XCTAssertTrue(normal.lines.contains("Orientation: ARKit camera-to-world"))
        XCTAssertTrue(normal.lines.contains("Motion t=4.000s"))
        let degraded = PoseOverlayModel.make(visible: true, tracking: TrackingQualityClassifier.classify(state: .recovering), epoch: 3, pose: nil, motion: nil)
        XCTAssertTrue(degraded.lines.contains("Pose: unavailable"))
        XCTAssertTrue(degraded.lines.contains("Motion: unavailable"))
    }

    private func unavailableSnapshot() -> TrackingSnapshot { TrackingSnapshot(quality: .unavailable, poseEvidenceEligible: false) }

    func testPoseDiagnosticsExportIsDeterministicAndRejectsNonFiniteData() throws {
        let pose = AlignedPose(sample: PoseSample(timestamp: 2, transform: Array(repeating: 0, count: 16), tracking: .normal), delta: 0.01, status: "available")
        let record = PoseDiagnosticRecord(captureID: "b", captureTimestamp: 2, pose: pose, motion: nil, epoch: 1)
        let bytes = try PoseDiagnosticsExporter.encode(records: [record])
        XCTAssertTrue(String(decoding: bytes, as: UTF8.self).contains("1.0.0"))
        XCTAssertThrowsError(try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "bad", captureTimestamp: .infinity, pose: pose, motion: nil, epoch: 1)])) { error in
            XCTAssertEqual(error as? PoseDiagnosticsError, .nonFinite)
        }
    }

    func testPoseDiagnosticsRejectsMalformedSensorShapesAndRedactsIdentifiers() throws {
        let malformedPose = AlignedPose(sample: PoseSample(timestamp: 2, transform: [1, 2], tracking: .normal), delta: 0, status: "available")
        XCTAssertThrowsError(try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "../private", captureTimestamp: 2, pose: malformedPose, motion: nil, epoch: 1)])) { error in
            XCTAssertEqual(error as? PoseDiagnosticsError, .malformedTransform)
        }
        let pose = AlignedPose(sample: PoseSample(timestamp: 2, transform: CoordinateTransform.identity.values, tracking: .normal), delta: 0, status: "available")
        let malformedMotion = MotionSampleRecord(monotonicTimestamp: 2, attitude: [0], rotationRate: [0])
        XCTAssertThrowsError(try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "../private", captureTimestamp: 2, pose: pose, motion: malformedMotion, epoch: 1)])) { error in
            XCTAssertEqual(error as? PoseDiagnosticsError, .malformedMotion)
        }
        let data = try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "../private", captureTimestamp: 2, pose: pose, motion: nil, epoch: 1)])
        XCTAssertTrue(String(decoding: data, as: UTF8.self).contains("_private"))
    }

    func testNewScanDraftNormalizesAndValidatesM02Modes() throws {
        let draft = try NewScanDraftValidator.make(name: "  Kenya Bottle  ", type: .bottle, mode: .guidedOrbit, notes: "  note  ", now: Date(timeIntervalSince1970: 0), sessionID: "s1")
        XCTAssertEqual(draft.packageName, "Kenya Bottle")
        XCTAssertEqual(draft.notes, "note")
        XCTAssertEqual(draft.captureMode, .guidedOrbit)
        XCTAssertThrowsError(try NewScanDraftValidator.make(name: " ", type: .bottle, mode: .freehand)) { XCTAssertEqual($0 as? NewScanDraftError, .emptyName) }
        XCTAssertThrowsError(try NewScanDraftValidator.make(name: String(repeating: "x", count: 121), type: .bottle, mode: .freehand)) { XCTAssertEqual($0 as? NewScanDraftError, .nameTooLong) }
    }

    func testNewScanWorkflowCoversCancelStartFailureAndAllM02Modes() {
        var workflow = NewScanWorkflowModel()
        XCTAssertNil(workflow.start(name: "", type: .bottle, mode: .freehand, sessionID: "s1"))
        if case .validationFailed = workflow.state {} else { XCTFail("invalid start must be visible in workflow state") }
        XCTAssertNotNil(workflow.start(name: "Bottle", type: .bottle, mode: .freehand, sessionID: "s1"))
        XCTAssertNotNil(workflow.start(name: "Bottle", type: .bottle, mode: .guidedOrbit, sessionID: "s2"))
        XCTAssertNotNil(workflow.start(name: "Bottle", type: .bottle, mode: .turntable, sessionID: "s3"))
        workflow.cancel()
        XCTAssertEqual(workflow.state, .cancelled)
    }

    func testSessionStorageLayoutSeparatesSourcesDerivativesAndTemps() {
        let layout = SessionStorageLayout(root: URL(fileURLWithPath: "/tmp/packlab"), sessionID: "s1")
        XCTAssertTrue(layout.images.path.hasSuffix("s1/images"))
        XCTAssertTrue(layout.previews.path.hasSuffix("s1/previews"))
        XCTAssertTrue(layout.temporary.path.hasSuffix("s1/tmp"))
        XCTAssertNotEqual(layout.images, layout.previews)
        XCTAssertTrue(layout.photoRecords.path.hasSuffix("s1/records"))
    }

    func testSessionStoreAcceptedCaptureReopenAndStaleTempRecovery() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "s1", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "p1", sequence: 0, sourceFilename: "p1.heic", metadataFilename: "p1.json", acceptedAt: Date(timeIntervalSince1970: 0))
        try await store.storeAcceptedCapture(source: Data([1, 2]), record: record, metadata: Data("{}".utf8), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "s1", nextSequence: 1, epoch: 0, acceptedIDs: ["p1"])))
        FileManager.default.createFile(atPath: layout.temporary.appendingPathComponent(".stale.tmp-1").path, contents: Data([0]))
        if case .resumable(let state) = try await store.reopen(requiredSourceIDs: []) { XCTAssertEqual(state.acceptedIDs, ["p1"]) } else { XCTFail("session should reopen") }
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.temporary.appendingPathComponent(".stale.tmp-1").path))
        do { try await store.storeAcceptedCapture(source: Data([3]), record: record, metadata: Data("{}".utf8), state: Data()) ; XCTFail("duplicate capture must be rejected") } catch { XCTAssertEqual(error as? SessionStorageError, .duplicateID) }
    }

    func testGalleryDeleteRequiresConfirmationAndRetakeUsesNewIdentity() throws {
        var gallery = GalleryModel(entries: [GalleryEntry(id: "a", previewPath: "previews/a.jpg", sourcePath: "images/a.heic", sequence: 0)])
        XCTAssertThrowsError(try gallery.delete(id: "a", confirmed: false))
        try gallery.retake(replacing: "a", with: GalleryEntry(id: "b", previewPath: "previews/b.jpg", sourcePath: "images/b.heic", sequence: 1))
        XCTAssertEqual(gallery.replacementTrace["a"], "b")
        try gallery.delete(id: "a", confirmed: true)
        XCTAssertEqual(gallery.entries.map(\.id), ["b"])
    }

    func testSessionGalleryDetectsMissingPreviewAndPersistsDeleteRetakeAudit() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        let session = ScanSessionStore(layout: layout)
        try await session.create(NewScanDraft(sessionID: "s1", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "a", sequence: 0, sourceFilename: "a.heic", metadataFilename: "a.json")
        try await session.storeAcceptedCapture(source: Data([1]), record: record, metadata: Data("{}".utf8), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "s1", nextSequence: 1, epoch: 0, acceptedIDs: ["a"])))
        let gallery = SessionGalleryStore(layout: layout)
        let degradedEntries = try await gallery.load()
        XCTAssertEqual(degradedEntries.first?.status, "degraded")
        let replacement = AcceptedCaptureRecord(captureID: "b", sequence: 1, sourceFilename: "b.heic", metadataFilename: "b.json")
        try await gallery.retake(replacing: "a", source: Data([2]), record: replacement, metadata: Data("{}".utf8))
        try await gallery.delete(id: "b", confirmed: true)
        XCTAssertTrue(FileManager.default.fileExists(atPath: layout.sessionRoot.appendingPathComponent("gallery-audit.json").path))
    }

    func testSessionResumeBlocksMissingStaleAndVersionMismatchedRecords() {
        let valid = PersistedSessionState(sessionID: "s", nextSequence: 2, epoch: 1, acceptedIDs: ["a", "b"])
        XCTAssertEqual(SessionResumeValidator.disposition(state: valid, requiredSourceIDs: ["a", "b"]), .resumable)
        XCTAssertEqual(SessionResumeValidator.disposition(state: nil, requiredSourceIDs: []), .blocked("missing_state"))
        let mismatch = PersistedSessionState(sessionID: "s", schemaVersion: "2.0.0", nextSequence: 0, epoch: 0, acceptedIDs: [])
        XCTAssertEqual(SessionResumeValidator.disposition(state: mismatch, requiredSourceIDs: []), .blocked("version_mismatch"))
    }

    func testSessionDiscoveryReconstructsHistoryAndBlocksMissingOrVersionMismatch() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        try FileManager.default.createDirectory(at: layout.images, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: layout.previews, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: layout.photoRecords, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: layout.temporary, withIntermediateDirectories: true)
        try JSONEncoder().encode(NewScanDraft(sessionID: "s1", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)).write(to: layout.metadata)
        try JSONEncoder().encode(PersistedSessionState(sessionID: "s1", nextSequence: 2, epoch: 3, acceptedIDs: ["a"], rejectedIDs: ["r"], replacementTrace: ["a": "b"])).write(to: layout.state)
        try Data([1]).write(to: layout.images.appendingPathComponent("a.heic"))
        try JSONEncoder().encode(AcceptedCaptureRecord(captureID: "a", sequence: 0, sourceFilename: "a.heic", metadataFilename: "a.json")).write(to: layout.photoRecords.appendingPathComponent("a.json"))
        let candidates = await SessionDiscoveryService(root: root).discover()
        XCTAssertEqual(candidates.first?.state?.rejectedIDs, ["r"])
        XCTAssertEqual(candidates.first?.state?.replacementTrace["a"], "b")
        XCTAssertEqual(candidates.first?.disposition, .resumable)
    }

    func testFinalizationGateRequiresPhotoAndMetadataPayloads() throws {
        let input = FinalizationInput(manifest: Data("{}".utf8), payloads: [:], destination: URL(fileURLWithPath: "/tmp/out.packscan"))
        XCTAssertThrowsError(try SessionFinalizer().validate(input)) { error in XCTAssertEqual(error as? FinalizationError, .invalidManifest) }
    }

    func testPackScanWriterRejectsPythonIncompatiblePaths() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let metadata = Data("{}".utf8)
        let image = Data([1])
        let writer = PackScanWriter()

        for invalidPath in ["images/" + String(repeating: "a", count: 1_025), "images/bad\u{1F}name.heic"] {
            let payloads = ["metadata/photos.json": metadata, invalidPath: image]
            let manifest = try JSONSerialization.data(withJSONObject: [
                "schema_version": "1.0.0",
                "capture_id": "path-limits",
                "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization],
                "payloads": [
                    ["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)],
                    ["path": invalidPath, "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)],
                ],
            ])
            XCTAssertThrowsError(try writer.write(manifestJSON: manifest, payloads: payloads, to: root.appendingPathComponent(UUID().uuidString + ".packscan")))
        }
    }

    func testPackScanWriterCentralDirectoryFollowsZipSpecLayout() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let metadata = Data("{}".utf8)
        let image = Data([1, 2, 3])
        let manifest = try JSONSerialization.data(withJSONObject: [
            "schema_version": "1.0.0",
            "capture_id": "zip-layout",
            "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization],
            "payloads": [
                ["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)],
                ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)],
            ],
        ])
        let destination = root.appendingPathComponent("layout.packscan")
        try PackScanWriter().write(manifestJSON: manifest, payloads: ["metadata/photos.json": metadata, "images/p.heic": image], to: destination)
        let zip = [UInt8](try Data(contentsOf: destination))
        func u16(_ at: Int) -> Int { Int(zip[at]) | Int(zip[at + 1]) << 8 }
        func u32(_ at: Int) -> Int { u16(at) | u16(at + 2) << 16 }

        let eocd = zip.count - 22
        XCTAssertEqual(u32(eocd), 0x06054b50)
        let count = u16(eocd + 10)
        var cursor = u32(eocd + 16)
        var names: [String] = []
        for _ in 0..<count {
            XCTAssertEqual(u32(cursor), 0x02014b50)
            let nameLength = u16(cursor + 28), extraLength = u16(cursor + 30), commentLength = u16(cursor + 32)
            let localOffset = u32(cursor + 42)
            let name = String(decoding: zip[(cursor + 46)..<(cursor + 46 + nameLength)], as: UTF8.self)
            names.append(name)
            XCTAssertEqual(u32(localOffset), 0x04034b50, name)
            let localNameLength = u16(localOffset + 26)
            XCTAssertEqual(String(decoding: zip[(localOffset + 30)..<(localOffset + 30 + localNameLength)], as: UTF8.self), name)
            cursor += 46 + nameLength + extraLength + commentLength
        }
        XCTAssertEqual(cursor, eocd)
        XCTAssertEqual(Set(names), ["manifest.json", "metadata/photos.json", "checksums.json", "images/p.heic"])
    }

    func testCanonicalSessionManifestMatchesPackScanManifestSchema() throws {
        // Mirrors schemas/packscan/manifest.schema.json (validated by packlab_core.packscan on Windows).
        let required: Set<String> = ["schema_version", "capture_id", "created_at", "device", "capture_mode", "payloads", "source_evidence", "checksums"]
        let allowed = required.union(["started_at", "ended_at", "calibration_profile_ref", "part_role"])
        let kinds: Set<String> = ["image", "photo_metadata", "mask", "preview", "thumbnail", "diagnostics", "calibration", "other"]
        let payloads = ["metadata/photos.json": Data("{}".utf8), "images/p.heic": Data([1]), "metadata/accepted-records/p.json": Data("{}".utf8)]
        func matches(_ value: Any?, _ pattern: String) -> Bool { (value as? String)?.range(of: pattern, options: .regularExpression) != nil }
        for mode in CaptureModeID.allCases {
            let draft = NewScanDraft(sessionID: "6F9619FF-8B86-D011-B42D-00C04FC964FF", packageName: "Bottle", packageType: .bottle, captureMode: mode, createdAt: Date(timeIntervalSince1970: 1_790_000_000.25))
            let object = try XCTUnwrap(JSONSerialization.jsonObject(with: SessionGalleryStore.packScanManifest(draft: draft, payloads: payloads)) as? [String: Any])
            XCTAssertTrue(required.isSubset(of: object.keys), "\(mode)")
            XCTAssertTrue(Set(object.keys).isSubset(of: allowed), "\(mode)")
            XCTAssertEqual(object["schema_version"] as? String, "1.0.0")
            XCTAssertTrue(matches(object["capture_id"], "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"))
            XCTAssertTrue(matches(object["created_at"], "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]+)?Z$"), "\(String(describing: object["created_at"]))")
            let device = try XCTUnwrap(object["device"] as? [String: Any])
            XCTAssertEqual(device["platform"] as? String, "iOS")
            XCTAssertTrue(matches(device["model"], "^.{1,128}$"))
            XCTAssertTrue(matches(device["os_version"], "^[0-9]+\\.[0-9]+(\\.[0-9]+)?$"), "\(String(describing: device["os_version"]))")
            XCTAssertTrue(Set(device.keys).isSubset(of: ["platform", "model", "os_version", "device_identifier", "lens"]))
            let captureMode = try XCTUnwrap(object["capture_mode"] as? [String: Any])
            XCTAssertEqual(captureMode["version"] as? Int, 1)
            switch captureMode["mode"] as? String {
            case "freehand":
                XCTAssertNotEqual(mode, .guidedOrbit)
                XCTAssertTrue(Set(captureMode.keys).isSubset(of: ["mode", "version", "parameters"]))
            case "guided_orbit":
                let parameters = try XCTUnwrap(captureMode["parameters"] as? [String: Any])
                XCTAssertEqual(parameters["orbit_axis"] as? String, "subject_vertical")
                let coverage = try XCTUnwrap(parameters["coverage"] as? [String: Any])
                let sector = try XCTUnwrap(coverage["target_sector_deg"] as? Double)
                XCTAssertTrue(sector > 0 && sector < 360)
                let minimumViews = try XCTUnwrap(coverage["minimum_view_count"] as? Int)
                XCTAssertGreaterThanOrEqual(minimumViews, 1)
            default:
                XCTFail("capture_mode \(String(describing: captureMode["mode"])) is not schema-valid for a multi-photo session")
            }
            let evidence = try XCTUnwrap(object["source_evidence"] as? [String: Any])
            XCTAssertEqual(evidence["immutable"] as? Bool, true)
            XCTAssertEqual(evidence["authority"] as? String, "original_capture")
            let declared = try XCTUnwrap(object["payloads"] as? [[String: Any]])
            XCTAssertEqual(Set(declared.compactMap { $0["path"] as? String }), Set(payloads.keys))
            for item in declared {
                XCTAssertTrue(kinds.contains(item["kind"] as? String ?? ""), "\(item)")
                XCTAssertEqual(Set(item.keys), ["path", "kind", "required", "authority", "size_bytes", "sha256"])
                XCTAssertTrue(matches(item["sha256"], "^[0-9a-f]{64}$"))
            }
            let checksums = try XCTUnwrap(object["checksums"] as? [String: Any])
            XCTAssertEqual(checksums["canonicalization"] as? String, PackScanWriter.checksumCanonicalization)
            XCTAssertNil(object["part_role"], "a draft without a role is assembled and must omit part_role")
        }
        // PL-0482: part_role mirrors the schema enum; assembled (the absent-key meaning) is omitted.
        let schemaRoles: Set<String> = ["closure", "closure_flipped", "body", "body_flipped", "assembled", "assembled_flipped", "body_interior"]
        XCTAssertEqual(Set(ScanPartRole.allCases.map(\.rawValue)), schemaRoles)
        for role in ScanPartRole.allCases {
            let draft = NewScanDraft(sessionID: "role-\(role.rawValue)", packageName: "Jar", packageType: .jar, captureMode: .guidedOrbit, partRole: role)
            let object = try XCTUnwrap(JSONSerialization.jsonObject(with: SessionGalleryStore.packScanManifest(draft: draft, payloads: payloads)) as? [String: Any])
            XCTAssertTrue(Set(object.keys).isSubset(of: allowed), "\(role)")
            XCTAssertEqual(object["part_role"] as? String, role == .assembled ? nil : role.rawValue, "\(role)")
            let coverage = try XCTUnwrap(((object["capture_mode"] as? [String: Any])?["parameters"] as? [String: Any])?["coverage"] as? [String: Any])
            XCTAssertEqual(coverage["minimum_view_count"] as? Int, 16, "\(role)")
        }
    }

    @MainActor
    func testPL0482ScanRoleDraftHistoryAndChecklist() throws {
        // Sessions written before roles existed decode as assembled.
        let legacy = NewScanDraft(sessionID: "old", packageName: "Jar", packageType: .jar, captureMode: .guidedOrbit, createdAt: Date(timeIntervalSince1970: 1))
        var json = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(legacy)) as? [String: Any])
        json.removeValue(forKey: "partRole")
        let decoded = try JSONDecoder().decode(NewScanDraft.self, from: JSONSerialization.data(withJSONObject: json))
        XCTAssertNil(decoded.partRole)
        XCTAssertEqual(decoded.role, .assembled)
        // The wizard path carries the chosen role; default is assembled.
        XCTAssertEqual(try NewScanDraftValidator.make(name: "Jar", type: .jar, mode: .guidedOrbit).role, .assembled)
        let body = try NewScanDraftValidator.make(name: "Jar", type: .jar, mode: .guidedOrbit, presetID: .matteHDPE, partRole: .bodyFlipped)
        XCTAssertEqual(try JSONDecoder().decode(NewScanDraft.self, from: JSONEncoder().encode(body)).role, .bodyFlipped)
        XCTAssertThrowsError(try NewScanDraftValidator.make(name: "Jar", type: .jar, mode: .turntable, presetID: .turntable, partRole: .bodyInterior)) { XCTAssertEqual($0 as? NewScanDraftError, .interiorNeedsHandheldOrbit) }
        var workflow = NewScanWorkflowModel()
        var started: NewScanDraft?
        XCTAssertTrue(NewScanActionCoordinator.start(workflow: &workflow, name: "Jar", type: .jar, mode: .guidedOrbit, notes: "", partRole: .closureFlipped) { started = $0 })
        XCTAssertEqual(started?.role, .closureFlipped)
        // History checklist: per package name, the six outer scans; unusable rows and the interior do not count.
        func entry(_ id: String, _ name: String, _ role: ScanPartRole?, degraded: String? = nil) -> ScanHistoryEntry {
            ScanHistoryEntry(id: id, packageName: name, packageType: .jar, partRole: role, date: nil, previewPath: nil, exportState: "exported", degradedReason: degraded)
        }
        let entries = [entry("1", "Jar", .assembled), entry("2", "Jar", .body), entry("3", "Jar", .bodyInterior), entry("4", "Jar", .closure, degraded: "missing_preview"), entry("5", "Cap", nil)]
        XCTAssertEqual(LocalScanHistoryView.partChecklist(entries), ["Jar: 2/6 part scans, missing Closure, Closure upside down, Body upside down, Assembled upside down"])
        let complete = ScanPartRole.outerScans.enumerated().map { entry("\($0.offset)", "Jar", $0.element) }
        XCTAssertEqual(LocalScanHistoryView.partChecklist(complete), ["Jar: all 6 part scans done"])
        XCTAssertEqual(ScanPartRole.missingOuterScans(present: Set(ScanPartRole.allCases)), [])
    }

    func testPL0489BodyInteriorUsesSteepStrictOrbit() {
        let interior = PackagingPresetCatalog.preset(for: .glossyPET, role: .bodyInterior)
        XCTAssertEqual(interior.id, .glossyPET)
        XCTAssertEqual(interior.coverage.orbit.rings.map(\.id), ["h60", "h70", "h80"])
        XCTAssertEqual(interior.coverage.orbit.azimuthBinCount, 16)
        XCTAssertTrue(interior.coverage.orbit.strictOrder)
        XCTAssertEqual(interior.coverage.ringRequirements.requirements.map(\.minimumSectorCount), [16, 16, 16])
        XCTAssertNil(PackagingPresetCatalog.preset(for: .asymmetricJerrycan, role: .bodyInterior).coverage.asymmetricCoverage)
        XCTAssertTrue(CaptureProtocolViewModel.methodLines(for: interior).contains("Take 16 photos per height (one every 22.5°) at 3 heights, 10° apart — 48 photos."), "\(CaptureProtocolViewModel.methodLines(for: interior))")
        // Every other role keeps the chosen preset; turntable never gets the steep orbit.
        for role in ScanPartRole.allCases where role != .bodyInterior { XCTAssertEqual(PackagingPresetCatalog.preset(for: .glossyPET, role: role), PackagingPresetCatalog.glossyPET) }
        XCTAssertEqual(PackagingPresetCatalog.preset(for: nil, role: .assembled), PackagingPresetCatalog.matteHDPE)
        XCTAssertEqual(PackagingPresetCatalog.preset(for: .turntable, role: .bodyInterior), PackagingPresetCatalog.turntable)
        XCTAssertEqual(NewScanDraft(packageName: "Jar", packageType: .jar, captureMode: .guidedOrbit, presetID: .glossyPET, partRole: .bodyInterior).capturePreset, interior)
        // Elevation bands [55, 65), [65, 75), [75, 85); the outer 10..50 deg rings are out of range.
        let configuration = interior.coverage.orbit
        func ring(_ degrees: Double) -> CoveragePoseObservation {
            CoveragePoseMapper.map(captureID: "c", pose: orbitPose(0, tan(degrees * Double.pi / 180), -1), configuration: configuration, center: [0, 0, 0])
        }
        for (degrees, id) in [(55.0, "h60"), (64.9, "h60"), (65, "h70"), (75, "h80"), (84.9, "h80")] { XCTAssertEqual(ring(degrees).sector?.ringID, id, "\(degrees)") }
        for degrees in [10.0, 50, 54.9, 85] { XCTAssertEqual(ring(degrees).status, "elevation_out_of_range", "\(degrees)") }
        XCTAssertEqual(configuration.rings.map { OrbitGuidance.heightName(ringID: $0.id) }, ["60° above (into the opening)", "70° above", "80° above (straight into the opening)"])
    }

    @MainActor
    func testRingLabelsAreHumanInChipsToastsAndHints() {
        XCTAssertEqual(OrbitCoverageConfiguration.standardRings.map { OrbitGuidance.shortName(ringID: $0.id) }, ["10°", "20°", "30°", "40°", "50°"])
        XCTAssertEqual(OrbitGuidance.shortName(ringID: "closure"), "closure")
        XCTAssertEqual(OrbitGuidance.shortName(ringID: "high"), "high")
        let allowed = ManualCaptureDecision(allowed: true, warnings: [], blockingReasons: [])
        let placed = CoveragePoseObservation(captureID: "p", sector: CoverageSector(ringID: "h30", azimuthIndex: 2), azimuthDegrees: 50, elevationDegrees: 30, status: "available")
        XCTAssertEqual(CaptureToast.text(decision: allowed, saved: true, observation: placed, newlyCovered: true, capturedCount: 35, totalCount: 80), "Saved: 30° ring, wedge 3 (35/80)")
        XCTAssertEqual(CoverageDisplayItem(sector: CoverageSector(ringID: "h50", azimuthIndex: 0), status: .missing).label, "50° sector 1 missing")
        XCTAssertEqual(ContentView.manualBlockHint("capture_out_of_order"), "Out of order — go back to the blue wedge")
        XCTAssertFalse(RingCoverageEvaluation(snapshot: OrbitCoverageModel(configuration: OrbitCoverageConfiguration()).snapshot()).guidance.joined().contains("h10"))
        XCTAssertFalse(CaptureRuntimeViewModel.coverageRestartedMessage.isEmpty)
    }

    func testPL0119CanonicalWorkflowRequiresAuthoritativeRecordsAndUsesSourceEntryPoint() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "canonical")
        try FileManager.default.createDirectory(at: layout.sessionRoot, withIntermediateDirectories: true)
        let image = Data([1, 2, 3])
        let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))]))
        let record = AcceptedCaptureRecord(captureID: "p", sequence: 0, sourceFilename: "p.heic", metadataFilename: "p.json")
        let payloads = ["metadata/photos.json": metadata, "images/p.heic": image]
        let manifest = try JSONSerialization.data(withJSONObject: ["schema_version": "1.0.0", "capture_id": "canonical", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]])
        let destination = root.appendingPathComponent("canonical.packscan")
        try CanonicalSessionFinalizationWorkflow().finalize(layout: layout, records: [record], immutableSourceBytes: ["p.heic": image, "p.json": metadata], manifest: manifest, payloads: payloads, destination: destination)
        XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
        XCTAssertThrowsError(try CanonicalSessionFinalizationWorkflow().finalize(layout: layout, records: [], immutableSourceBytes: [:], manifest: manifest, payloads: payloads, destination: root.appendingPathComponent("other.packscan"))) { XCTAssertEqual($0 as? FinalizationError, .invalidManifest) }
        XCTAssertThrowsError(try CanonicalSessionFinalizationWorkflow().finalize(layout: layout, records: [record], immutableSourceBytes: ["p.heic": image], manifest: manifest, payloads: payloads, destination: root.appendingPathComponent("missing-source.packscan"))) { XCTAssertEqual($0 as? FinalizationError, .invalidMetadataBinding) }
    }

    func testPL0119InjectedFinalizationFailuresLeaveNoPartialArtifactsAndPreservePriorExport() throws {
        let stages = ["finalization.packageWrite", "finalization.record", "finalization.packageMove", "finalization.packageCommit", "finalization.checksum", "finalization.recordCommit"]
        for stage in stages {
            let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            defer { try? FileManager.default.removeItem(at: root) }
            let layout = SessionStorageLayout(root: root, sessionID: "failure")
            try FileManager.default.createDirectory(at: layout.sessionRoot, withIntermediateDirectories: true)
            let image = Data([1, 2, 3]); let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))]))
            let record = AcceptedCaptureRecord(captureID: "p", sequence: 0, sourceFilename: "p.heic", metadataFilename: "p.json")
            let payloads = ["metadata/photos.json": metadata, "images/p.heic": image]
            let manifest = try JSONSerialization.data(withJSONObject: ["schema_version": "1.0.0", "capture_id": "failure", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]])
            let destination = root.appendingPathComponent("failure.packscan")
            XCTAssertThrowsError(try CanonicalSessionFinalizationWorkflow(finalizer: SessionFinalizer(failureInjector: { $0 == stage })).finalize(layout: layout, records: [record], immutableSourceBytes: ["p.heic": image, "p.json": metadata], manifest: manifest, payloads: payloads, destination: destination))
            XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path), stage)
            XCTAssertFalse(FileManager.default.fileExists(atPath: layout.finalization.path), stage)
            let partials = try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil).filter { $0.lastPathComponent.contains(".partial") }
            XCTAssertTrue(partials.isEmpty, stage)
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "prior"); try FileManager.default.createDirectory(at: layout.sessionRoot, withIntermediateDirectories: true)
        let destination = root.appendingPathComponent("prior.packscan"); let priorBytes = Data([9, 9, 9]); let prior = SessionFinalizationRecord(sessionID: "prior", state: .exported, packagePath: destination.path, packageBytes: priorBytes.count, packageSHA256: SourceIntegrity.digest(priorBytes)); try priorBytes.write(to: destination); try JSONEncoder().encode(prior).write(to: layout.finalization)
        XCTAssertThrowsError(try SessionFinalizer(failureInjector: { $0 == "finalization.packageMove" }).finalize(FinalizationInput(manifest: Data("{}".utf8), payloads: [:], destination: destination, sessionRoot: layout.sessionRoot)))
        XCTAssertEqual(try Data(contentsOf: destination), priorBytes); XCTAssertEqual(try JSONDecoder().decode(SessionFinalizationRecord.self, from: Data(contentsOf: layout.finalization)), prior)
    }

    func testFinalizationGateDistinguishesBindingAndChecksumFailures() throws {
        let image = Data([1, 2, 3])
        let unavailable = PackScanNumericMeasurement(status: .unavailable)
        let wire = PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: unavailable, exposure: unavailable, iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: unavailable)
        let validMetadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [wire]))
        let manifestObject: [String: Any] = ["schema_version": "1.0.0", "capture_id": "gate", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": validMetadata.count, "sha256": SourceIntegrity.digest(validMetadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": "bad"]]]
        let manifest = try JSONSerialization.data(withJSONObject: manifestObject)
        let input = FinalizationInput(manifest: manifest, payloads: ["metadata/photos.json": validMetadata, "images/p.heic": image], destination: URL(fileURLWithPath: "/tmp/out.packscan"))
        XCTAssertThrowsError(try SessionFinalizer().validate(input)) { error in XCTAssertEqual(error as? FinalizationError, .checksumFailure) }
        let empty = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: []))
        let emptyManifestObject: [String: Any] = ["schema_version": "1.0.0", "capture_id": "gate", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": empty.count, "sha256": SourceIntegrity.digest(empty)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]]
        let emptyInput = FinalizationInput(manifest: try JSONSerialization.data(withJSONObject: emptyManifestObject), payloads: ["metadata/photos.json": empty, "images/p.heic": image], destination: URL(fileURLWithPath: "/tmp/out.packscan"))
        XCTAssertThrowsError(try SessionFinalizer().validate(emptyInput)) { error in XCTAssertEqual(error as? FinalizationError, .invalidMetadataBinding) }
    }

    func testHistoryIndexSortsDeterministicallyAndKeepsDegradedEntries() {
        let index = ScanHistoryIndex()
        let entries = [ScanHistoryEntry(id: "b", packageName: "B", packageType: .bottle, date: Date(timeIntervalSince1970: 1), previewPath: nil, exportState: "in_progress"), ScanHistoryEntry(id: "a", packageName: "A", packageType: .jar, date: Date(timeIntervalSince1970: 2), previewPath: "previews/a.jpg", exportState: "exported")]
        XCTAssertEqual(index.sorted(entries).map(\.id), ["a", "b"])
        XCTAssertEqual(index.degraded(id: "missing", reason: "corrupt_record").exportState, "unavailable")
    }

    func testLocalScanHistoryDerivesEntriesAndRetainsDegradedRows() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        try FileManager.default.createDirectory(at: layout.previews, withIntermediateDirectories: true)
        try JSONEncoder().encode(NewScanDraft(sessionID: "s1", packageName: "Bottle", packageType: .bottle, captureMode: .freehand, createdAt: Date(timeIntervalSince1970: 1))).write(to: layout.metadata)
        let entries = await LocalScanHistoryStore(root: root).load()
        XCTAssertEqual(entries.first?.degradedReason, "missing_preview")
        XCTAssertEqual(entries.first?.packageName, "Bottle")
    }

    func testDeletionPlanRequiresConfirmationAndStaysInsideRoot() {
        let root = URL(fileURLWithPath: "/tmp/packlab")
        let session = root.appendingPathComponent("s1")
        XCTAssertThrowsError(try SessionDeletionPlan(root: root, session: session).validate(confirmed: false)) { XCTAssertEqual($0 as? DeletionError, .confirmationRequired) }
        XCTAssertThrowsError(try SessionDeletionPlan(root: root, session: session).validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .nonAuthoritative) }
        XCTAssertThrowsError(try SessionDeletionPlan(root: root, session: URL(fileURLWithPath: "/tmp/other")).validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .outsideRoot) }
    }

    func testAuthoritativeDeletionRemovesSessionAndRejectsTraversal() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        try FileManager.default.createDirectory(at: layout.sessionRoot, withIntermediateDirectories: true)
        let candidate = SessionResumeCandidate(id: "s1", draft: nil, disposition: .resumable, state: nil)
        let plan = SessionDeletionPlan(root: root, candidate: candidate)
        // The Files/USB pickup copy of the finalized package is deleted with the session.
        let pickup = root.appendingPathComponent("pickup", isDirectory: true)
        try FileManager.default.createDirectory(at: pickup, withIntermediateDirectories: true)
        try Data([1, 2, 3]).write(to: pickup.appendingPathComponent("s1.packscan"))
        try Data([4]).write(to: pickup.appendingPathComponent("other.packscan"))
        let report = try await SafeSessionDeleter(pickupDirectory: pickup).deleteDetailed(plan: plan, confirmed: true)
        XCTAssertEqual(report.sessionID, "s1")
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.sessionRoot.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: pickup.appendingPathComponent("s1.packscan").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: pickup.appendingPathComponent("other.packscan").path), "only this session's copy is removed")
        let traversal = SessionDeletionPlan(root: root, session: root.appendingPathComponent("../escape"))
        XCTAssertThrowsError(try traversal.validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .outsideRoot) }
    }


    func testStableTrackedSampleIsAccepted() async {
        let service = FoundationCaptureQualityService(maximumMotionMagnitude: 1.0)
        let result = await service.evaluate(
            CaptureQualitySample(motionMagnitude: 0.25, trackingAvailable: true)
        )

        XCTAssertTrue(result.isAcceptable)
        XCTAssertEqual(result.reason, "acceptable")
    }

    func testSimulatorMotionFallbackDoesNotCreateSensorEvidence() async {
        let service = SimulatorMotionService()
        await service.start()
        let sample = await service.latestSample()
        let state = await SimulatorARTrackingService().state()

        XCTAssertNil(sample)
        XCTAssertEqual(state, .unavailable)
    }

    func testDiagnosticsRedactsSecretsAndPrivatePathsBeforeRetention() async {
        let logger = DiagnosticsLogger()
        await logger.record(
            category: "auth",
            code: "token",
            message: #"api_key=secret123 path=C:\Users\Alice\private\capture.json Bearer abc.def"#
        )

        let entries = await logger.snapshot()
        XCTAssertEqual(entries.count, 1)
        let entry = entries[0]
        XCTAssertTrue(entry.message.contains("[REDACTED_SECRET]"))
        XCTAssertTrue(entry.message.contains("[USER_PATH]"))
        XCTAssertFalse(entry.message.contains("secret123"))
        XCTAssertFalse(entry.message.contains("Alice"))
        XCTAssertFalse(entry.message.contains("abc.def"))
    }

    func testDiagnosticsCapabilityExportIsConstrainedAndSanitized() throws {
        let environment = DiagnosticsEnvironment(
            appVersion: "api_key=version-secret",
            buildNumber: "1.0",
            capabilities: ["Camera", "GPU: RTX 4090", "/Users/alice/private", "token=hidden"]
        )
        let data = try DiagnosticsExporter().prepareUserInitiatedExport(
            entries: [DiagnosticsEntry(sequence: 0, timestamp: Date(), level: .info, category: "test", code: "safe", message: "ok")],
            environment: environment
        )
        let json = String(decoding: data, as: UTF8.self)

        XCTAssertTrue(json.contains("camera"))
        XCTAssertTrue(json.contains("gpu-rtx-4090"))
        XCTAssertFalse(json.contains("version-secret"))
        XCTAssertFalse(json.contains("alice"))
        XCTAssertFalse(json.contains("hidden"))
    }

    func testDiagnosticsRetentionRemainsBounded() async {
        let logger = DiagnosticsLogger(capacity: 2)
        for sequence in 0..<3 {
            await logger.record(category: "test", code: "entry", message: "\(sequence)")
        }

        let entries = await logger.snapshot()
        XCTAssertEqual(entries.count, 2)
        XCTAssertEqual(entries.map(\.message), ["1", "2"])
    }

    func testDiagnosticsEmptyExportFailsClosed() async {
        do {
            _ = try await DiagnosticsExporter().prepareUserInitiatedExport(from: DiagnosticsLogger())
            XCTFail("An empty diagnostics export must fail closed")
        } catch let error as DiagnosticsExportError {
            XCTAssertEqual(error, .empty)
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
    }

    func testPL0069AuthorizationMustPrecedeStartedState() {
        var policy = PreviewLifecyclePolicy()
        XCTAssertFalse(policy.beginAuthorizedStart(.denied))
        XCTAssertFalse(policy.isStarted)
        XCTAssertTrue(policy.beginAuthorizedStart(.authorized))
        policy.markStartedAfterSuccessfulStart()
        XCTAssertTrue(policy.isStarted)
    }

    func testPL0071AcceptedStillCarriesMonotonicCaptureEvidence() {
        let still = AcceptedStill(captureID: "p1", sourceBytes: Data([1]), dimensions: CaptureDimensions(width: 1, height: 1), capturedAt: Date(timeIntervalSince1970: 0), monotonicTimestamp: 12.5)
        XCTAssertEqual(still.monotonicTimestamp, 12.5)
        XCTAssertEqual(still.captureID, "p1")
    }

    func testPL0072MetadataExtractorFailsClosedForUnsupportedBytes() {
        XCTAssertThrowsError(try SourceMetadataExtractor.extract(from: Data())) { XCTAssertEqual($0 as? SourceMetadataError, .unsupported) }
        XCTAssertEqual(SourceMetadataExtractor.decodedDimensions(from: Data()), nil)
    }

    func testPL0073FocusCannotLockBeforeObservedStabilization() {
        var focus = FocusPolicy()
        XCTAssertEqual(focus.begin(capabilities: FocusCapabilities(point: true, lock: true)), .focusing)
        XCTAssertEqual(focus.lock(capabilities: FocusCapabilities(point: true, lock: true)), .failed)
        XCTAssertEqual(focus.state, .focusing)
        XCTAssertEqual(focus.stabilize(), .continuous)
        XCTAssertEqual(focus.lock(capabilities: FocusCapabilities(point: true, lock: true)), .locked)
    }

    func testPL0074ExposureReadingIsPersistableOnlyWhenValid() throws {
        let reading = try ExposureCaptureBinding(reading: ExposureCaptureReading(exposureSeconds: 0.02, iso: 200, bias: 0), state: .locked)
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let base = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 2, height: 2), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date())
        let bound = AcceptedPhotoMetadataFactory.withCaptureReadings(base, exposure: reading, whiteBalance: nil)
        XCTAssertEqual(bound.iso.value, 200)
        XCTAssertEqual(bound.exposureSeconds.source, "device_api")
    }

    func testPL0075WhiteBalanceRequiresObservedReadingBeforeAcceptedMetadata() throws {
        let binding = try WhiteBalanceCaptureBinding(reading: WhiteBalanceCaptureReading(temperatureKelvin: 5000), state: .locked)
        XCTAssertTrue(binding.reading.isValid)
        XCTAssertThrowsError(try WhiteBalanceCaptureBinding(reading: WhiteBalanceCaptureReading(temperatureKelvin: 999)))
    }

    func testPL0076SchemaMapperRejectsStatusValueInconsistency() {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let metadata = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable, value: 10), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date())
        XCTAssertThrowsError(try PackScanPhotoMetadataWire.from(metadata)) { XCTAssertEqual($0 as? PhotoMetadataBindingError, .schemaViolation) }
    }

    func testPL0077RecoveryCancelsOnlyInFlightCaptureAndRetriesRestart() {
        var model = CameraRecoveryIntegrationModel()
        XCTAssertTrue(model.beginCapture(id: "in-flight"))
        model.signal(.runtimeError)
        XCTAssertNil(model.inFlightCaptureID)
        XCTAssertEqual(model.machine.state, .restarting)
        model.signal(.restartFailed)
        XCTAssertEqual(model.machine.state, .restarting)
        model.signal(.restartFailed)
        XCTAssertEqual(model.machine.state, .failed)
    }

    func testPL0078HealthMonitorGateIsTheCaptureAdmissionBoundary() {
        var controller = CaptureAdmissionController()
        controller.update(.warning(DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .fair, availableStorageBytes: 500_000_000, batteryLevel: 0.5, batteryStateAvailable: true))))
        XCTAssertTrue(controller.allowsCapture)
        controller.update(.hardStop(DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .critical, availableStorageBytes: 1, batteryLevel: 0.01, batteryStateAvailable: true))))
        XCTAssertFalse(controller.allowsCapture)
    }

    func testPL0079FoundationTrackingServiceUsesOneLifecycleContract() async {
        let service = FoundationARTrackingService(isAvailable: true)
        await service.start()
        let runningState = await service.state()
        let runningSnapshot = await service.snapshot()
        XCTAssertEqual(runningState, .tracking)
        XCTAssertTrue(runningSnapshot.poseEvidenceEligible)
        await service.stop()
        let stoppedState = await service.state()
        XCTAssertEqual(stoppedState, .idle)
    }

    func testPL0080AcceptedStillUsesTheARKitMonotonicDomainBridge() {
        let wall = Date(timeIntervalSince1970: 50)
        let bridge = TimestampDomainBridge(wallReference: wall, monotonicReference: 5)
        XCTAssertEqual(bridge.monotonic(for: wall.addingTimeInterval(0.25)), 5.25, accuracy: 0.000001)
    }

    func testPL0081MotionRecordsCarryAttitudeAndRotationRateBehindBoundedBuffer() {
        var buffer = MotionBuffer(capacity: 2)
        buffer.append(MotionSampleRecord(monotonicTimestamp: 1, attitude: [0, 0, 0, 1], rotationRate: [0.1, 0.2, 0.3]))
        buffer.append(MotionSampleRecord(monotonicTimestamp: 2, attitude: [0, 0, 0, 1], rotationRate: [0.4, 0.5, 0.6]))
        buffer.append(MotionSampleRecord(monotonicTimestamp: 3, attitude: [0, 0, 0, 1], rotationRate: [0.7, 0.8, 0.9]))
        XCTAssertEqual(buffer.samples.count, 2)
        XCTAssertEqual(buffer.samples.last?.rotationRate, [0.7, 0.8, 0.9])
    }

    func testPL0082GoldenCoordinateRotationsAndBasisVersion() {
        XCTAssertEqual(CoordinateTransform.rotationX(.pi / 2).values[6], -1, accuracy: 1e-12)
        XCTAssertEqual(CoordinateTransform.rotationY(.pi / 2).values[8], -1, accuracy: 1e-12)
        XCTAssertEqual(CoordinateTransform.rotationZ(.pi / 2).values[4], 1, accuracy: 1e-12)
        XCTAssertEqual(PackScanCoordinateContract.basisConversion, "arkit_to_packscan_identity_shared_right_handed_basis_v1")
    }

    func testPL0083TrackingRecoveryHysteresisRetainsDiagnostics() {
        var recovery = TrackingRecoveryPolicy(requiredStableNormalFrames: 2)
        XCTAssertFalse(recovery.update(state: .normal).poseEvidenceEligible)
        XCTAssertFalse(recovery.update(state: .limited, limitation: .insufficientFeatures).poseEvidenceEligible)
        XCTAssertFalse(recovery.update(state: .normal).poseEvidenceEligible)
        XCTAssertTrue(recovery.update(state: .normal).poseEvidenceEligible)
        XCTAssertEqual(recovery.diagnostics.count, 4)
    }

    func testPL0084ResetEpochSeparatesOldPoseAndRetainsReason() {
        var epochs = SessionEpochCoordinator()
        epochs.reset(reason: .trackingDegraded)
        XCTAssertFalse(epochs.accepts(poseEpoch: 0))
        XCTAssertFalse(epochs.accepts(poseEpoch: 1))
        epochs.recovered()
        XCTAssertTrue(epochs.accepts(poseEpoch: 1))
        XCTAssertEqual(epochs.lastReason, .trackingDegraded)
    }

    func testPL0085OverlayUsesCurrentPoseMotionAndEpoch() {
        let snapshot = TrackingSnapshot(quality: .normal, poseEvidenceEligible: true, message: "Tracking ready")
        let pose = PoseSample(timestamp: 3, transform: CoordinateTransform.identity.values, tracking: .normal)
        let motion = MotionSampleRecord(monotonicTimestamp: 3, attitude: [0, 0, 0, 1], rotationRate: [0, 0, 0])
        let overlay = PoseOverlayModel.make(visible: true, tracking: snapshot, epoch: 4, pose: pose, motion: motion)
        XCTAssertTrue(overlay.lines.contains("Epoch: 4"))
        XCTAssertTrue(overlay.lines.contains { $0.contains("Motion t=") })
    }

    func testPL0086DiagnosticsExportCarriesUnitsAndUsesPrivacyBoundary() throws {
        let pose = AlignedPose(sample: PoseSample(timestamp: 1, transform: CoordinateTransform.identity.values, tracking: .normal), delta: 0, status: "available")
        let data = try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "../private", captureTimestamp: 1, pose: pose, motion: nil, epoch: 0)])
        let json = String(decoding: data, as: UTF8.self)
        XCTAssertTrue(json.contains("basis_conversion")); XCTAssertTrue(json.contains("translation_unit")); XCTAssertFalse(json.contains("../private"))
    }

    func testPL0087WorkflowSeamInvokesStartOnlyForValidDraft() {
        var workflow = NewScanWorkflowModel()
        XCTAssertNil(workflow.start(name: "", type: .bottle, mode: .freehand, sessionID: "bad"))
        XCTAssertNotNil(workflow.start(name: "Bottle", type: .bottle, mode: .guidedOrbit, sessionID: "good"))
        if case .started(let draft) = workflow.state { XCTAssertEqual(draft.captureMode, .guidedOrbit) } else { XCTFail("valid draft must reach started state") }
    }

    func testPL0088CanonicalRecordReopenRequiresSourceAndRecordTogether() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "atomic")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "atomic", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "p1", sequence: 0, sourceFilename: "p1.heic", metadataFilename: "p1.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "atomic", nextSequence: 1, epoch: 0, acceptedIDs: ["p1"]))
        try await store.storeAcceptedCapture(source: Data([1]), record: record, metadata: Data("{}".utf8), state: state)
        XCTAssertEqual(try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("p1.json"))).captureID, "p1")
    }

    func testPL0089GalleryOrderingAndReplacementTraceRemainDeterministic() throws {
        var gallery = GalleryModel(entries: [GalleryEntry(id: "a", previewPath: nil, sourcePath: "images/a.heic", sequence: 0)])
        try gallery.retake(replacing: "a", with: GalleryEntry(id: "b", previewPath: nil, sourcePath: "images/b.heic", sequence: 1))
        XCTAssertEqual(gallery.replacementTrace["a"], "b")
        XCTAssertEqual(gallery.entries.map(\.id), ["a", "b"])
    }

    func testPL0090ResumeValidatorBlocksMissingCorruptAndVersionMismatchedState() {
        XCTAssertEqual(SessionResumeValidator.disposition(state: nil, requiredSourceIDs: []), .blocked("missing_state"))
        XCTAssertEqual(SessionResumeValidator.disposition(state: PersistedSessionState(sessionID: "s", schemaVersion: "2.0.0", nextSequence: 0, epoch: 0, acceptedIDs: []), requiredSourceIDs: []), .blocked("version_mismatch"))
        XCTAssertEqual(SessionResumeValidator.disposition(state: PersistedSessionState(sessionID: "s", nextSequence: 1, epoch: 0, acceptedIDs: ["missing"]), requiredSourceIDs: []), .blocked("missing_source"))
    }

    func testPL0090DiscoveryUsesRecoveredStateBlocksCorruptionAndDiscardsOnlyResumableSessions() async throws {
        let stages = ["transaction.prepare", "transaction.sourceStage", "transaction.recordStage", "transaction.stateStage", "transaction.sourceCommit", "transaction.recordCommit", "transaction.stateCommit"]
        for stage in stages {
            let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let layout = SessionStorageLayout(root: root, sessionID: "resume"); let store = ScanSessionStore(layout: layout, failureInjector: { $0 == stage }); try await store.create(NewScanDraft(sessionID: "resume", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let record = AcceptedCaptureRecord(captureID: "capture", sequence: 0, sourceFilename: "capture.heic", metadataFilename: "capture.json"); do { try await store.storeAcceptedCapture(source: Data([1]), record: record, metadata: try JSONEncoder().encode(record), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "resume", nextSequence: 1, epoch: 0, acceptedIDs: ["capture"]))) } catch { }; let candidates = await SessionDiscoveryService(root: root).discover(); XCTAssertEqual(candidates.first?.disposition, .resumable, stage); XCTAssertEqual(candidates.first?.state?.acceptedIDs, [], stage)
        }
        let staleRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: staleRoot) }; let staleLayout = SessionStorageLayout(root: staleRoot, sessionID: "stale"); let staleStore = ScanSessionStore(layout: staleLayout); try await staleStore.create(NewScanDraft(sessionID: "stale", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); try FileManager.default.createDirectory(at: staleLayout.temporary.appendingPathComponent(".txn-stale"), withIntermediateDirectories: true); let stale = await SessionDiscoveryService(root: staleRoot).discover(); XCTAssertEqual(stale.first?.disposition, .blocked("corrupt_transaction"))
        let corruptRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: corruptRoot) }; let corruptLayout = SessionStorageLayout(root: corruptRoot, sessionID: "corrupt"); let corruptStore = ScanSessionStore(layout: corruptLayout); try await corruptStore.create(NewScanDraft(sessionID: "corrupt", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let corruptRecord = AcceptedCaptureRecord(captureID: "capture", sequence: 0, sourceFilename: "capture.heic", metadataFilename: "capture.json"); try await corruptStore.storeAcceptedCapture(source: Data([1]), record: corruptRecord, metadata: try JSONEncoder().encode(corruptRecord), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "corrupt", nextSequence: 1, epoch: 0, acceptedIDs: ["capture"]))); try FileManager.default.removeItem(at: corruptLayout.images.appendingPathComponent("capture.heic")); let missingSource = await SessionDiscoveryService(root: corruptRoot).discover(); XCTAssertEqual(missingSource.first?.disposition, .blocked("missing_or_corrupt_record"))
        let versionRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: versionRoot) }; let versionLayout = SessionStorageLayout(root: versionRoot, sessionID: "version"); let versionStore = ScanSessionStore(layout: versionLayout); try await versionStore.create(NewScanDraft(sessionID: "version", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); try JSONEncoder().encode(PersistedSessionState(sessionID: "version", schemaVersion: "9", nextSequence: 0, epoch: 0, acceptedIDs: [])).write(to: versionLayout.state); let versionCandidate = await SessionDiscoveryService(root: versionRoot).discover(); XCTAssertEqual(versionCandidate.first?.disposition, .blocked("version_mismatch"))
        let discardRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: discardRoot) }; let discardLayout = SessionStorageLayout(root: discardRoot, sessionID: "discard"); let discardStore = ScanSessionStore(layout: discardLayout); try await discardStore.create(NewScanDraft(sessionID: "discard", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let discovered = await SessionDiscoveryService(root: discardRoot).discover(); guard let candidate = discovered.first else { return XCTFail("resumable candidate missing") }; XCTAssertEqual(candidate.disposition, .resumable); try await SafeSessionDeleter().delete(plan: SessionDeletionPlan(root: discardRoot, candidate: candidate), confirmed: true); XCTAssertFalse(FileManager.default.fileExists(atPath: discardLayout.sessionRoot.path)); let blocked = SessionResumeCandidate(id: "blocked", draft: nil, disposition: .blocked("corrupt_transaction"), state: nil); XCTAssertThrowsError(try SessionDeletionPlan(root: discardRoot, candidate: blocked).validate(confirmed: true))
    }

    func testPL0091FinalizationCanonicalizationConstantMatchesM02() {
        XCTAssertEqual(PackScanWriter.checksumCanonicalization, "sha256_32_bytes_lowercase_hex_64_chars_v1")
    }

    func testPL0092HistoryRetainsDegradedStateInsteadOfDowngradingCorruption() {
        let entry = ScanHistoryIndex().degraded(id: "s1", reason: "corrupt_finalization")
        XCTAssertEqual(entry.exportState, "unavailable")
        XCTAssertEqual(entry.degradedReason, "corrupt_finalization")
    }

    func testPL0093DeletionRequiresAuthoritativeCandidateIdentity() {
        let root = URL(fileURLWithPath: "/tmp/packlab")
        let directPlan = SessionDeletionPlan(root: root, session: root.appendingPathComponent("s1"))
        XCTAssertThrowsError(try directPlan.validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .nonAuthoritative) }
        let blocked = SessionDeletionPlan(root: root, candidate: SessionResumeCandidate(id: "s1", draft: nil, disposition: .blocked("corrupt"), state: nil))
        XCTAssertThrowsError(try blocked.validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .outsideRoot) }
    }

    func testPreviewAuthorizationAndFailureLifecycleRecover() {
        var lifecycle = PreviewLifecyclePolicy()
        XCTAssertFalse(lifecycle.beginAuthorizedStart(.denied))
        XCTAssertFalse(lifecycle.isStarted)
        XCTAssertTrue(lifecycle.beginAuthorizedStart(.authorized))
        lifecycle.markStartedAfterSuccessfulStart()
        XCTAssertTrue(lifecycle.isStarted)
        XCTAssertTrue(lifecycle.stopIfNeeded())
        XCTAssertTrue(lifecycle.beginAuthorizedStart(.authorized))
        lifecycle.markStartedAfterSuccessfulStart()
        XCTAssertTrue(lifecycle.stopIfNeeded())
        XCTAssertEqual(PreviewAuthorizationResolver.state(for: .denied), .denied)
        XCTAssertEqual(PreviewAuthorizationResolver.state(for: CameraServiceError.failed("start")), .error("start"))
    }

    func testStillAdapterBoundaryRejectsDuplicateAndSessionStop() {
        var lifecycle = StillCaptureLifecycle()
        XCTAssertTrue(lifecycle.begin())
        XCTAssertTrue(lifecycle.complete(success: false))
        XCTAssertFalse(lifecycle.complete(success: true))
        lifecycle.reset()
        XCTAssertTrue(lifecycle.begin())
        XCTAssertTrue(lifecycle.complete(success: true))
    }

    func testSourceDerivativeAndSchemaBoundariesAreFailClosed() throws {
        let bytes = Data([1, 2, 3])
        let record = OriginalSourceRecord(captureID: "p1", filename: "p1.heic", dimensions: CaptureDimensions(width: 3, height: 2), orientation: "portrait", sha256: SourceIntegrity.digest(bytes))
        XCTAssertNoThrow(try SourceIntegrity.validateDerivative(URL(fileURLWithPath: "/tmp/p1.jpg"), master: URL(fileURLWithPath: "/tmp/p1.heic")))
        XCTAssertThrowsError(try SourceIntegrity.validateDerivative(URL(fileURLWithPath: "/tmp/p1.heic"), master: URL(fileURLWithPath: "/tmp/p1.heic")))
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let bad = PhotoCaptureMetadata(photoID: "p1", imagePath: "images/p1.heic", sequence: 0, originalFilename: "p1.heic", pixelDimensions: record.dimensions, orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .available, value: -1, source: "device_api"), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date())
        XCTAssertThrowsError(try PackScanPhotoMetadataWire.from(bad)) { XCTAssertEqual($0 as? PhotoMetadataBindingError, .schemaViolation) }
    }

    func testActualReadingsBindIntoAcceptedPhotoMetadata() throws {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let base = PhotoCaptureMetadata(photoID: "p1", imagePath: "images/p1.heic", sequence: 0, originalFilename: "p1.heic", pixelDimensions: CaptureDimensions(width: 10, height: 8), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date())
        let exposure = try ExposureCaptureBinding(reading: ExposureCaptureReading(exposureSeconds: 0.01, iso: 400, bias: 0), state: .locked)
        let wb = try WhiteBalanceCaptureBinding(reading: WhiteBalanceCaptureReading(temperatureKelvin: 5200), state: .locked)
        let bound = AcceptedPhotoMetadataFactory.withCaptureReadings(base, exposure: exposure, whiteBalance: wb)
        XCTAssertEqual(bound.exposureSeconds.value, 0.01)
        XCTAssertEqual(bound.iso.value, 400)
        XCTAssertEqual(bound.whiteBalanceKelvin.value, 5200)
    }

    func testHealthAdmissionBlocksHardStopButAllowsWarning() {
        var admission = CaptureAdmissionController()
        let warning = DeviceHealthCaptureGate.evaluate(DeviceHealthSnapshot(thermal: .fair, availableStorageBytes: 500_000_000, batteryLevel: 0.5, batteryStateAvailable: true))
        admission.update(warning)
        XCTAssertTrue(admission.allowsCapture)
        admission.update(DeviceHealthCaptureGate.evaluate(DeviceHealthSnapshot(thermal: .critical, availableStorageBytes: 1, batteryLevel: 0.01, batteryStateAvailable: true)))
        XCTAssertFalse(admission.allowsCapture)
        XCTAssertNotNil(admission.rejectReason())
    }

    func testPoseClockBridgeBindsAcceptedStillAndExactBoundaries() {
        let bridge = TimestampDomainBridge(wallReference: Date(timeIntervalSince1970: 100), monotonicReference: 10)
        let still = AcceptedStill(captureID: "p1", sourceBytes: Data([1]), dimensions: CaptureDimensions(width: 1, height: 1), capturedAt: Date(timeIntervalSince1970: 100.1))
        var buffer = PoseBuffer()
        buffer.append(PoseSample(timestamp: 10.2, transform: CoordinateTransform.identity.values, tracking: .normal))
        XCTAssertEqual(AcceptedStillPoseBinder.bind(still: still, buffer: buffer, bridge: bridge)?.aligned.status, "available")
        XCTAssertEqual(PoseAligner.nearest(to: 10.1, samples: [PoseSample(timestamp: 10.2, transform: CoordinateTransform.identity.values, tracking: .normal)], tolerance: 0.1).status, "available")
        XCTAssertEqual(PoseAligner.nearest(to: 10.301, samples: [PoseSample(timestamp: 10.2, transform: CoordinateTransform.identity.values, tracking: .normal)], tolerance: 0.1).status, "stale")
    }

    func testCoordinateGoldensAndBasisContract() {
        let x = CoordinateTransform.rotationX(.pi / 2).values
        let y = CoordinateTransform.rotationY(.pi / 2).values
        let z = CoordinateTransform.rotationZ(.pi / 2).values
        XCTAssertEqual(x[5], 0, accuracy: 1e-12); XCTAssertEqual(x[6], -1, accuracy: 1e-12); XCTAssertEqual(x[9], 1, accuracy: 1e-12)
        XCTAssertEqual(y[0], 0, accuracy: 1e-12); XCTAssertEqual(y[2], 1, accuracy: 1e-12); XCTAssertEqual(y[8], -1, accuracy: 1e-12)
        XCTAssertEqual(z[0], 0, accuracy: 1e-12); XCTAssertEqual(z[1], -1, accuracy: 1e-12); XCTAssertEqual(z[4], 1, accuracy: 1e-12)
        XCTAssertEqual(PackScanCoordinateContract.basisConversion, "arkit_to_packscan_identity_shared_right_handed_basis_v1")
    }

    func testDiagnosticsExportContainsVersionedUnitsAndRejectsBadRecords() throws {
        let pose = AlignedPose(sample: PoseSample(timestamp: 2, transform: CoordinateTransform.identity.values, tracking: .normal), delta: 0, status: "available")
        let data = try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "safe", captureTimestamp: 2, pose: pose, motion: nil, epoch: 1)])
        let json = String(decoding: data, as: UTF8.self)
        XCTAssertTrue(json.contains("basis_conversion")); XCTAssertTrue(json.contains("translation_unit")); XCTAssertTrue(json.contains("attitude_order"))
        XCTAssertThrowsError(try PoseDiagnosticsExporter.encode(records: [PoseDiagnosticRecord(captureID: "", captureTimestamp: 2, pose: pose, motion: nil, epoch: 1)])) { XCTAssertEqual($0 as? PoseDiagnosticsError, .invalidCaptureID) }
    }

    func testTransactionRecordIsCanonicalAndReopenRejectsMissingRecord() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "tx")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "tx", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "p1", sequence: 0, sourceFilename: "p1.heic", metadataFilename: "p1.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "tx", nextSequence: 1, epoch: 0, acceptedIDs: ["p1"]))
        try await store.storeAcceptedCapture(source: Data([1]), record: record, metadata: Data("{}".utf8), state: state)
        XCTAssertEqual(try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("p1.json"))), record)
        try FileManager.default.removeItem(at: layout.photoRecords.appendingPathComponent("p1.json"))
        if case .blocked(let reason) = try await store.reopen(requiredSourceIDs: []) { XCTAssertEqual(reason, "missing_or_corrupt_record") } else { XCTFail("missing record must block reopen") }
    }

    /// Field issue (History on a real iPhone): the `exports/` folder of finalized packages was
    /// listed as an "Unavailable scan", and sessions showed "missing_preview" because nothing
    /// wrote a thumbnail. Sessions are now recognised by structure and the thumbnail is
    /// derived from the first accepted photo.
    func testHistoryIgnoresExportsFolderAndDerivesThumbnailFromFirstAcceptedPhoto() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let exports = root.appendingPathComponent("exports", isDirectory: true)
        try FileManager.default.createDirectory(at: exports, withIntermediateDirectories: true)
        try Data([1, 2, 3]).write(to: exports.appendingPathComponent("old.packscan"))
        let layout = SessionStorageLayout(root: root, sessionID: "s1")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "s1", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "p", sequence: 0, sourceFilename: "p.heic", metadataFilename: "p.json")
        let jpeg = try XCTUnwrap(makeJPEGFixture(width: 64, height: 48))
        try await store.storeAcceptedCapture(source: jpeg, record: record, metadata: JSONEncoder().encode(record), state: JSONEncoder().encode(PersistedSessionState(sessionID: "s1", nextSequence: 1, epoch: 0, acceptedIDs: ["p"])))

        let entries = await LocalScanHistoryStore(root: root).load()
        XCTAssertEqual(entries.map(\.id), ["s1"])
        let entry = try XCTUnwrap(entries.first)
        XCTAssertNil(entry.degradedReason)
        let preview = try XCTUnwrap(entry.previewPath)
        XCTAssertEqual(URL(fileURLWithPath: preview).lastPathComponent, "p-thumbnail.jpg")
        XCTAssertTrue(FileManager.default.fileExists(atPath: preview))
        // The source photo is untouched; the thumbnail is a separate derivative.
        XCTAssertEqual(try Data(contentsOf: layout.images.appendingPathComponent("p.heic")), jpeg)
        let candidates = await SessionDiscoveryService(root: root).discover()
        XCTAssertEqual(candidates.map(\.id), ["s1"])
    }

    func testHistoryMarksCorruptFinalizationAsDegraded() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "history")
        try FileManager.default.createDirectory(at: layout.previews, withIntermediateDirectories: true)
        try JSONEncoder().encode(NewScanDraft(sessionID: "history", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)).write(to: layout.metadata)
        try Data("not-json".utf8).write(to: layout.finalization)
        let entries = await LocalScanHistoryStore(root: root).load()
        XCTAssertEqual(entries.first?.exportState, "corrupt")
        XCTAssertEqual(entries.first?.degradedReason, "corrupt_finalization")
    }

    func testFinalizerWritesRealPackageAndKeepsSessionResumableOnDestinationFailure() throws {
        XCTAssertEqual(CRC32.checksum(Data("123456789".utf8)), 0xcbf43926)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let image = Data([1, 2, 3])
        let unavailable = PackScanNumericMeasurement(status: .unavailable)
        let wire = PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: unavailable, exposure: unavailable, iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: unavailable)
        let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [wire]))
        let manifestObject: [String: Any] = ["schema_version": "1.0.0", "capture_id": "session", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]]
        let manifest = try JSONSerialization.data(withJSONObject: manifestObject)
        let destination = root.appendingPathComponent("out.packscan")
        try SessionFinalizer().finalize(FinalizationInput(manifest: manifest, payloads: ["metadata/photos.json": metadata, "images/p.heic": image], destination: destination, sessionRoot: root))
        XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: root.appendingPathComponent("finalization.json").path))
        // Finalizing the intact exported session again is a no-op, not an error.
        XCTAssertEqual(try SessionFinalizer().finalize(FinalizationInput(manifest: manifest, payloads: ["metadata/photos.json": metadata, "images/p.heic": image], destination: destination, sessionRoot: root)), .alreadyFinalized)
        XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
    }

    func testRefinalizeKeepsIntactPackageRebuildsCorruptOneAndExplainsOutOfSpace() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let image = Data([1, 2, 3])
        let unavailable = PackScanNumericMeasurement(status: .unavailable)
        let wire = PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: unavailable, exposure: unavailable, iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: unavailable)
        let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [wire]))
        let manifest = try JSONSerialization.data(withJSONObject: ["schema_version": "1.0.0", "capture_id": "session", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]] as [String: Any])
        let destination = root.appendingPathComponent("out.packscan")
        let input = FinalizationInput(manifest: manifest, payloads: ["metadata/photos.json": metadata, "images/p.heic": image], destination: destination, sessionRoot: root)
        XCTAssertEqual(try SessionFinalizer().finalize(input), .committed)
        let committed = try Data(contentsOf: destination)
        // Double finalize: success, package untouched.
        XCTAssertEqual(try SessionFinalizer().finalize(input), .alreadyFinalized)
        XCTAssertEqual(try Data(contentsOf: destination), committed)
        // Corrupted committed package: rebuilt and the record matches it again.
        try Data([0, 0]).write(to: destination)
        XCTAssertNil(SessionFinalizer.intactExport(sessionRoot: root, destination: destination))
        XCTAssertEqual(try SessionFinalizer().finalize(input), .committed)
        XCTAssertEqual(try Data(contentsOf: destination), committed)
        XCTAssertNotNil(SessionFinalizer.intactExport(sessionRoot: root, destination: destination))
        // Missing committed package: rebuilt as well.
        try FileManager.default.removeItem(at: destination)
        XCTAssertEqual(try SessionFinalizer().finalize(input), .committed)
        XCTAssertEqual(try Data(contentsOf: destination), committed)
        // Not enough free space: fails early with a readable message, prior record kept.
        try FileManager.default.removeItem(at: destination)
        let record = try Data(contentsOf: root.appendingPathComponent("finalization.json"))
        XCTAssertThrowsError(try SessionFinalizer(availableBytes: { _ in 1 }).finalize(input)) { error in
            guard case .packagingFailed(let detail)? = error as? FinalizationError else { return XCTFail("expected packagingFailed, got \(error)") }
            XCTAssertTrue(detail.hasPrefix("Not enough free space on the iPhone (needs about 1 MB"), detail)
            XCTAssertTrue(error.localizedDescription.contains("Not enough free space on the iPhone"), error.localizedDescription)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))
        XCTAssertEqual(try Data(contentsOf: root.appendingPathComponent("finalization.json")), record)
        // A real disk-full error from the file system maps to the same plain message.
        let diskFull = NSError(domain: NSCocoaErrorDomain, code: CocoaError.fileWriteOutOfSpace.rawValue)
        XCTAssertEqual(SessionFinalizer.plainDetail(diskFull, neededBytes: 30 * 1_048_576), "Not enough free space on the iPhone (needs about 30 MB). Free up space and finalize again.")
    }

    func testDeletionRejectsNonAuthoritativeAndReportsInjectedPartialFailure() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        try FileManager.default.createDirectory(at: root.appendingPathComponent("s1"), withIntermediateDirectories: true)
        let nonAuthoritative = SessionDeletionPlan(root: root, session: root.appendingPathComponent("s1"))
        XCTAssertThrowsError(try nonAuthoritative.validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .nonAuthoritative) }
        let candidate = SessionResumeCandidate(id: "s1", draft: nil, disposition: .resumable, state: nil)
        let report = try await SafeSessionDeleter(failureInjector: { _ in true }).deleteDetailed(plan: SessionDeletionPlan(root: root, candidate: candidate), confirmed: true)
        XCTAssertEqual(report.failures, [root.appendingPathComponent("s1").path])
    }

    @MainActor
    func testPL0069PreviewBridgeDrivesAuthorizationFailureAndSymmetricLifecycle() {
        final class Driver: PreviewSessionDriver {
            var isAttached = false; var isRunning = false; var attachCount = 0; var startCount = 0; var stopCount = 0; var detachCount = 0; var shouldFail = false
            func attach() throws { attachCount += 1; isAttached = true }
            func detach() { detachCount += 1; isAttached = false }
            func start() throws { startCount += 1; if shouldFail { throw CameraServiceError.failed("injected") }; isRunning = true }
            func stop() { stopCount += 1; isRunning = false }
        }
        let driver = Driver(); let bridge = PreviewBridgeController(driver: driver)
        bridge.appear(authorization: .denied); XCTAssertEqual(bridge.state, .denied); XCTAssertEqual(driver.startCount, 0)
        bridge.appear(authorization: .authorized); XCTAssertEqual(bridge.state, .running); XCTAssertEqual(driver.attachCount, 1); XCTAssertEqual(driver.startCount, 1)
        bridge.disappear(); XCTAssertEqual(driver.stopCount, 1); XCTAssertEqual(driver.detachCount, 1)
        driver.shouldFail = true; bridge.appear(authorization: .authorized); if case .error = bridge.state {} else { XCTFail("start failure must be visible") }; XCTAssertFalse(driver.isRunning)
    }

    @MainActor
    func testPL0071StillPhotoDriverCoreUsesSelectedLensAndExactOnceCallbacks() async throws {
        final class Driver: StillPhotoDriver {
            var canCapturePhoto = true; var delegate: (any StillPhotoDriverDelegate)?; var captures = 0; var cancellations = 0
            func capturePhoto() { captures += 1 }
            func cancelPhotoCapture() { cancellations += 1 }
            func finish(_ bytes: Data = Data([1, 2]), dimensions: CaptureDimensions = CaptureDimensions(width: 2, height: 1)) { delegate?.stillPhotoDriver(self, didFinish: bytes, dimensions: dimensions); delegate?.stillPhotoDriverDidFinishWithoutData(self) }
        }
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle); let driver = Driver(); let core = StillPhotoAdapterCore(driver: driver, selectedLens: lens, activeLensIdentifier: { "main" })
        let task = Task { try await core.requestOriginalStill() }; await Task.yield(); driver.finish(); let result = try await task.value
        XCTAssertEqual(result.bytes, Data([1, 2])); XCTAssertEqual(driver.captures, 1)
        let wrong = StillPhotoAdapterCore(driver: driver, selectedLens: lens, activeLensIdentifier: { "tele" }); do { _ = try await wrong.requestOriginalStill(); XCTFail("wrong lens must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("selected_lens_mismatch")) }
    }

    @MainActor
    func testPL0071StillPhotoAdapterTerminalPathsResumeOnceAndCancelAppropriately() async throws {
        final class Driver: StillPhotoDriver {
            var canCapturePhoto = true; var delegate: (any StillPhotoDriverDelegate)?; var captures = 0; var cancellations = 0
            func capturePhoto() { captures += 1 }
            func cancelPhotoCapture() { cancellations += 1 }
            func finishWithoutData() { delegate?.stillPhotoDriverDidFinishWithoutData(self) }
            func finish(_ bytes: Data = Data([7, 8])) { delegate?.stillPhotoDriver(self, didFinish: bytes, dimensions: CaptureDimensions(width: 2, height: 1)) }
        }
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let missingDriver = Driver(); let missing = StillPhotoAdapterCore(driver: missingDriver, selectedLens: lens, activeLensIdentifier: { "main" })
        let missingTask = Task { try await missing.requestOriginalStill() }; await Task.yield(); missingDriver.finishWithoutData(); missingDriver.finish();
        do { _ = try await missingTask.value; XCTFail("missing data must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("photo_capture_completed_without_data")) }
        XCTAssertEqual(missingDriver.cancellations, 0)

        let overlapDriver = Driver(); let overlap = StillPhotoAdapterCore(driver: overlapDriver, selectedLens: lens, activeLensIdentifier: { "main" })
        let first = Task { try await overlap.requestOriginalStill() }; await Task.yield()
        do { _ = try await overlap.requestOriginalStill(); XCTFail("overlap must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("capture_in_flight")) }
        overlapDriver.finish(); _ = try await first.value; XCTAssertEqual(overlapDriver.cancellations, 0)

        let cancelledDriver = Driver(); let cancelled = StillPhotoAdapterCore(driver: cancelledDriver, selectedLens: lens, activeLensIdentifier: { "main" })
        let cancelledTask = Task { try await cancelled.requestOriginalStill() }; await Task.yield(); cancelledTask.cancel()
        do { _ = try await cancelledTask.value; XCTFail("task cancellation must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("capture_cancelled")) }
        XCTAssertEqual(cancelledDriver.cancellations, 1)

        let stoppedDriver = Driver(); let stopped = StillPhotoAdapterCore(driver: stoppedDriver, selectedLens: lens, activeLensIdentifier: { "main" })
        let stoppedTask = Task { try await stopped.requestOriginalStill() }; await Task.yield(); stopped.cancel()
        do { _ = try await stoppedTask.value; XCTFail("session stop must fail") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("session_stopped")) }
        stoppedDriver.finish(); XCTAssertEqual(stoppedDriver.cancellations, 1)
    }

    func testPL0072AcceptedStillPipelineRequiresImageSourceAndDecodedDimensions() throws {
        #if canImport(ImageIO)
        #if canImport(CoreGraphics) && canImport(UniformTypeIdentifiers)
        func fixture(_ type: UTType) throws -> Data {
            var pixels = [UInt8](repeating: 255, count: 2 * 3 * 4); let space = CGColorSpaceCreateDeviceRGB(); let context = CGContext(data: &pixels, width: 2, height: 3, bitsPerComponent: 8, bytesPerRow: 8, space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!; let image = context.makeImage()!; let data = NSMutableData(); let destination = CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil)!; CGImageDestinationAddImage(destination, image, nil); XCTAssertTrue(CGImageDestinationFinalize(destination)); return data as Data
        }
        for (type, name) in [(UTType.jpeg, "p.jpg"), (UTType.heic, "p.heic")] {
            let bytes = try fixture(type); let record = try OriginalSourceRecord.fromSource(captureID: "p", filename: name, dimensions: CaptureDimensions(width: 2, height: 3), orientation: "landscape", bytes: bytes); XCTAssertEqual(record.sha256, SourceIntegrity.digest(bytes)); XCTAssertFalse(record.metadataBytes.isEmpty); XCTAssertEqual(SourceMetadataExtractor.decodedDimensions(from: bytes), CaptureDimensions(width: 2, height: 3))
        }
        #else
        XCTAssertThrowsError(try OriginalSourceRecord.fromSource(captureID: "p", filename: "p.heic", dimensions: CaptureDimensions(width: 1, height: 1), orientation: "unknown", bytes: Data([1, 2, 3])))
        #endif
        #else
        XCTAssertThrowsError(try SourceMetadataExtractor.extract(from: Data()))
        #endif
    }

    @MainActor
    func testPL0073ToPL0075ControlBridgePublishesObservedStates() {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle); let bridge = CameraControlRuntimeBridge(lens: lens); var observed: [CameraCaptureControlState] = []; bridge.onStateChange = { observed.append($0) }
        bridge.setFocus(.continuous); bridge.setExposure(.metering); bridge.setWhiteBalance(.stabilizing)
        XCTAssertEqual(observed.last?.focus, .continuous); XCTAssertEqual(observed.last?.exposure, .metering); XCTAssertEqual(observed.last?.whiteBalance, .stabilizing)
    }

    @MainActor
    func testPL0073ToPL0075ViewModelPublishesTheBoundControlRuntimeState() {
        let tracking = SequenceTrackingService([]); let motion = SequenceMotionService(); let vm = CaptureRuntimeViewModel(trackingService: tracking, motionService: motion, healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        let bridge = CameraControlRuntimeBridge(lens: CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)); vm.bindCameraControls(bridge)
        bridge.setFocus(.locked); bridge.setExposure(.locked); bridge.setWhiteBalance(.locked)
        XCTAssertEqual(vm.controls.state.focus, .locked); XCTAssertEqual(vm.controls.state.exposure, .locked); XCTAssertEqual(vm.controls.state.whiteBalance, .locked)
    }

    func testPL0076ISORejectsForbiddenStatusValueAndAcceptsSchemaBoundaries() {
        let lens = CameraLensIdentity(identifier: "main", position: .back, kind: .wideAngle)
        let base = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable, value: 1, unit: "iso", source: "device_api"), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date())
        XCTAssertThrowsError(try PackScanPhotoMetadataWire.from(base))
        let valid = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: base.pixelDimensions, orientation: "portrait", lensIdentity: lens, focalLengthMM: base.focalLengthMM, exposureSeconds: base.exposureSeconds, iso: SourceMeasurement(status: .available, value: 1, unit: "iso", source: "device_api"), whiteBalanceKelvin: base.whiteBalanceKelvin, captureTimestamp: base.captureTimestamp)
        XCTAssertNoThrow(try PackScanPhotoMetadataWire.from(valid))
    }

    func testPL0078AdmissionBoundaryBlocksPhysicalBackendAndRecovers() async {
        final class Backend: StillPhotoBackend, @unchecked Sendable { var calls = 0; func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { calls += 1; return (Data([1]), CaptureDimensions(width: 1, height: 1)) } }
        let backend = Backend(); let service = AdmissionControlledStillCaptureService(backend: backend); var admission = CaptureAdmissionController(); admission.update(.hardStop(DeviceHealthPolicy.evaluate(DeviceHealthSnapshot(thermal: .critical, availableStorageBytes: 1, batteryLevel: 0, batteryStateAvailable: true)))); await service.updateAdmission(admission); if case .rejected = await service.capture(captureID: "blocked") {} else { XCTFail("hard stop must reject") }; XCTAssertEqual(backend.calls, 0); admission.update(.ready(DeviceHealthPolicy.evaluate(UnavailableDeviceHealthProvider().snapshot()))); await service.updateAdmission(admission); if case .accepted = await service.capture(captureID: "ready") {} else { XCTFail("ready state must capture") }; XCTAssertEqual(backend.calls, 1)
    }

    @MainActor
    func testPL0083AndPL0085RuntimeRefreshUsesInjectedServicesAndStops() async {
        let tracking = SequenceTrackingService([TrackingQualityClassifier.classify(state: .limited), TrackingQualityClassifier.classify(state: .normal), TrackingQualityClassifier.classify(state: .normal)]); let motion = SequenceMotionService(); let vm = CaptureRuntimeViewModel(trackingService: tracking, motionService: motion, healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false); await vm.start(); await vm.refresh(); XCTAssertFalse(vm.tracking.poseEvidenceEligible); await vm.refresh(); XCTAssertFalse(vm.tracking.poseEvidenceEligible); await vm.refresh(); XCTAssertTrue(vm.tracking.poseEvidenceEligible); let count = vm.trackingDiagnostics.count; await vm.stop(); await vm.refresh(); XCTAssertEqual(vm.trackingDiagnostics.count, count)
    }

    @MainActor
    func testPL0085OverlayPropagatesNewestPoseMotionAndEpochThenStops() async {
        let tracking = SequenceTrackingService([TrackingQualityClassifier.classify(state: .normal), TrackingQualityClassifier.classify(state: .normal), TrackingQualityClassifier.classify(state: .normal)])
        let motion = SequenceMotionService()
        let vm = CaptureRuntimeViewModel(trackingService: tracking, motionService: motion, healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        await vm.start(); await vm.refresh(); let firstPose = vm.pose; let firstMotion = vm.motion; let firstEpoch = vm.epoch
        await vm.refresh(); XCTAssertNotEqual(vm.pose?.timestamp, firstPose?.timestamp); XCTAssertNotEqual(vm.motion?.monotonicTimestamp, firstMotion?.monotonicTimestamp); XCTAssertGreaterThan(vm.epoch, firstEpoch); XCTAssertTrue(vm.overlay.lines.contains { $0.contains("Epoch: \(vm.epoch)") }); XCTAssertTrue(vm.overlay.lines.contains { $0.contains(String(format: "Pose t=%.3fs", vm.pose?.timestamp ?? -1)) }); XCTAssertTrue(vm.overlay.lines.contains { $0.contains(String(format: "Motion t=%.3fs", vm.motion?.monotonicTimestamp ?? -1)) })
        let stoppedPose = vm.pose; let stoppedMotion = vm.motion; let stoppedEpoch = vm.epoch; await vm.stop(); await vm.refresh(); XCTAssertEqual(vm.pose, stoppedPose); XCTAssertEqual(vm.motion, stoppedMotion); XCTAssertEqual(vm.epoch, stoppedEpoch)
    }

    @MainActor
    func testPL0080AndPL0081AcceptedStillOrchestrationPersistsPoseMotionAndReopens() async throws {
        struct Backend: TimestampedStillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([1, 2, 3]), CaptureDimensions(width: 2, height: 1)) }
            func lastCaptureMonotonicTimestamp() async -> TimeInterval? { 10 }
        }
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        await vm.bindStillCaptureBackend(Backend())
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "evidence"); let store = ScanSessionStore(layout: layout); try await store.create(NewScanDraft(sessionID: "evidence", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        var poses = PoseBuffer(); poses.append(PoseSample(timestamp: 10.05, transform: CoordinateTransform.identity.values, tracking: .normal)); poses.append(PoseSample(timestamp: 9.95, transform: CoordinateTransform.identity.values, tracking: .normal))
        var motion = MotionBuffer(); motion.append(MotionSampleRecord(monotonicTimestamp: 10.05, attitude: [0, 0, 0, 1], rotationRate: [1, 2, 3]))
        let record = AcceptedCaptureRecord(captureID: "capture", sequence: 0, sourceFilename: "capture.heic", metadataFilename: "capture.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "evidence", nextSequence: 1, epoch: 0, acceptedIDs: ["capture"]))
        let metadata = try JSONEncoder().encode(record)
        _ = try await vm.captureAndPersistAcceptedStill(captureID: "capture", record: record, metadata: metadata, state: state, store: store, poses: poses, motion: motion)
        let persisted = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("capture.json")))
        XCTAssertEqual(persisted.poseBinding?.aligned.status, "available"); XCTAssertEqual(persisted.motionBinding?.status, "available")
        if case .resumable(let recovered) = try await store.reopen(requiredSourceIDs: []) { XCTAssertEqual(recovered.acceptedIDs, ["capture"]) } else { XCTFail("accepted capture should reopen") }
        XCTAssertEqual(PoseBuffer().bind(captureID: "missing", timestamp: 10).aligned.status, "unavailable")
        XCTAssertEqual(poses.bind(captureID: "stale", timestamp: 20).aligned.status, "stale")
        XCTAssertEqual(MotionCaptureBinder.bind(captureID: "stale", timestamp: 20, records: motion.samples).status, "stale")
    }

    #if canImport(ARKit) && canImport(UIKit)
    @MainActor
    func testPL0079AndPL0084InjectedAROwnerLifecycleResetAndServiceMapping() async {
        @MainActor final class Driver: ARSessionLifecycleDriver {
            let session = ARSession(); let isSupported: Bool; var runs: [Bool] = []; var pauses = 0
            init(isSupported: Bool) { self.isSupported = isSupported }
            func run(resetTracking: Bool) { runs.append(resetTracking) }
            func pause() { pauses += 1 }
        }
        let unsupportedDriver = Driver(isSupported: false); let unsupportedOwner = SharedARSessionOwner(injectedDriver: unsupportedDriver); unsupportedOwner.start(); XCTAssertEqual(unsupportedOwner.policy.snapshot.quality, .limited); XCTAssertEqual(unsupportedDriver.runs.count, 0)
        let driver = Driver(isSupported: true); let owner = SharedARSessionOwner(injectedDriver: driver); owner.start(); owner.start(); XCTAssertEqual(driver.runs.count, 1); owner.stop(); owner.stop(); XCTAssertEqual(driver.pauses, 1)
        owner.start(); owner.applyTrackingEvent(.limited(.insufficientFeatures)); owner.applyTrackingEvent(.limited(.insufficientFeatures)); owner.applyTrackingEvent(.limited(.insufficientFeatures)); XCTAssertEqual(owner.epochCoordinator.lastReason, .trackingDegraded); XCTAssertTrue(owner.resetDiagnostics.contains { $0.reason == .trackingDegraded && $0.state == .relocalizing }); owner.applyTrackingEvent(.normal); XCTAssertEqual(owner.epochCoordinator.state, .recovered); XCTAssertTrue(owner.resetDiagnostics.contains { $0.state == .recovered })
        owner.reset(reason: .userRequested); let resetEpoch = owner.epochCoordinator.epoch; owner.reset(reason: .runtimeError); XCTAssertEqual(owner.epochCoordinator.epoch, resetEpoch + 1); XCTAssertEqual(Array(driver.runs.suffix(2)), [true, true])
        owner.sessionWasInterrupted(owner.session); XCTAssertEqual(owner.policy.snapshot.quality, .interrupted); owner.sessionInterruptionEnded(owner.session); XCTAssertEqual(owner.policy.snapshot.quality, .recovering); owner.session(owner.session, didFailWithError: NSError(domain: "test", code: 1)); XCTAssertEqual(owner.epochCoordinator.state, .failed)
        let service = ARKitTrackingService(owner: owner); let state = await service.state(); XCTAssertEqual(state, .limited)
    }

    #if canImport(AVFoundation)
    @MainActor
    func testSharedAROwnerIsTheSingleCameraOwnerAndReportsFrameBackedCameraSignals() async {
        @MainActor final class Driver: ARSessionLifecycleDriver {
            let session = ARSession(); var runs: [Bool] = []; var pauses = 0
            var isSupported: Bool { true }
            func run(resetTracking: Bool) { runs.append(resetTracking) }
            func pause() { pauses += 1 }
        }
        let driver = Driver(); let owner = SharedARSessionOwner(injectedDriver: driver)
        let recovery = CameraRecoveryOwner(interruptionTimeout: 6, scheduler: { _, _ in })
        var signals: [CameraRecoverySignal] = []; var restarts = 0
        owner.onCameraSignal = { signal in signals.append(signal); recovery.handle(signal) }
        recovery.setSessionRestart { restarts += 1; owner.restartCamera() }
        owner.start()
        XCTAssertEqual(signals, [])
        owner.noteFrameDelivered(); owner.noteFrameDelivered()
        XCTAssertEqual(signals, [.started]); XCTAssertEqual(recovery.machine.state, .running)
        owner.sessionWasInterrupted(owner.session)
        XCTAssertEqual(driver.runs, [false])
        XCTAssertEqual(owner.policy.snapshot.quality, .interrupted)
        XCTAssertEqual(recovery.machine.state, .interrupted)
        owner.sessionInterruptionEnded(owner.session)
        XCTAssertEqual(driver.runs, [false, false]); XCTAssertEqual(restarts, 1)
        XCTAssertEqual(recovery.machine.state, .restarting)
        owner.noteFrameDelivered()
        XCTAssertEqual(recovery.machine.state, .running)
        owner.session(owner.session, didFailWithError: NSError(domain: "test", code: 1))
        XCTAssertEqual(restarts, 2); XCTAssertEqual(driver.runs, [false, false, true])
        owner.noteFrameDelivered()
        XCTAssertEqual(signals, [.started, .interruption, .interruptionEnded, .restartSucceeded, .runtimeError, .restartSucceeded])
        XCTAssertEqual(recovery.machine.state, .running)
        owner.stop()
        XCTAssertEqual(driver.pauses, 1); XCTAssertEqual(signals.last, .stopped); XCTAssertEqual(recovery.machine.state, .idle)
    }

    @MainActor
    func testSharedAROwnerStillCaptureUsesOneTokenGuardedContinuation() async {
        @MainActor final class Driver: ARSessionLifecycleDriver {
            let session = ARSession(); var completions: [@Sendable (ARFrame?, (any Error)?) -> Void] = []
            var isSupported: Bool { true }
            func run(resetTracking: Bool) {}
            func pause() {}
            func captureHighResolutionFrame(completion: @escaping @Sendable (ARFrame?, (any Error)?) -> Void) { completions.append(completion) }
        }
        let driver = Driver(); let owner = SharedARSessionOwner(injectedDriver: driver)
        do { _ = try await owner.captureHighResolutionStill(); XCTFail("a stopped session must not capture") } catch { XCTAssertEqual(error as? CameraServiceError, .unavailable) }
        XCTAssertTrue(driver.completions.isEmpty)
        owner.start()
        let first = Task { @MainActor in try await owner.captureHighResolutionStill() }
        for _ in 0..<200 where driver.completions.isEmpty { await Task.yield() }
        XCTAssertEqual(driver.completions.count, 1)
        do { _ = try await owner.captureHighResolutionStill(); XCTFail("a second capture must not start") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("capture_in_flight")) }
        driver.completions[0](nil, NSError(domain: "arkit", code: 7))
        do { _ = try await first.value; XCTFail("a missing frame must fail") } catch { XCTAssertEqual((error as NSError).code, 7) }
        let second = Task { @MainActor in try await owner.captureHighResolutionStill() }
        for _ in 0..<200 where driver.completions.count < 2 { await Task.yield() }
        owner.sessionWasInterrupted(owner.session)
        do { _ = try await second.value; XCTFail("an interruption must cancel the capture") } catch { XCTAssertEqual(error as? CameraServiceError, .failed("camera_interrupted")) }
        owner.sessionInterruptionEnded(owner.session)
        let third = Task { @MainActor in try await owner.captureHighResolutionStill() }
        for _ in 0..<200 where driver.completions.count < 3 { await Task.yield() }
        XCTAssertEqual(driver.completions.count, 3)
        driver.completions[1](nil, NSError(domain: "arkit", code: 8))
        for _ in 0..<20 { await Task.yield() }
        driver.completions[2](nil, NSError(domain: "arkit", code: 9))
        do { _ = try await third.value; XCTFail("the third capture must get its own completion") } catch { XCTAssertEqual((error as NSError).code, 9) }
    }

    @MainActor
    func testSharedAROwnerMapsCameraUnauthorizedToPermissionDenied() {
        @MainActor final class Driver: ARSessionLifecycleDriver {
            let session = ARSession()
            var isSupported: Bool { true }
            func run(resetTracking: Bool) {}
            func pause() {}
        }
        let owner = SharedARSessionOwner(injectedDriver: Driver())
        let recovery = CameraRecoveryOwner(interruptionTimeout: 6, scheduler: { _, _ in })
        var restarts = 0
        owner.onCameraSignal = { recovery.handle($0) }
        recovery.setSessionRestart { restarts += 1 }
        owner.start(); owner.noteFrameDelivered()
        owner.session(owner.session, didFailWithError: ARError(.cameraUnauthorized))
        XCTAssertEqual(recovery.machine.state, .denied); XCTAssertEqual(restarts, 0)
        owner.start(); owner.noteFrameDelivered()
        owner.session(owner.session, didFailWithError: NSError(domain: "test", code: 1))
        XCTAssertEqual(recovery.machine.state, .restarting); XCTAssertEqual(restarts, 1)
    }
    #endif
    #endif

    #if canImport(AVFoundation)
    @MainActor
    func testPL0077UnifiedRecoveryOwnerUsesOneObserverSetCancellationRestartAndRuntimeUI() async {
        let center = NotificationCenter(); let session = AVCaptureSession(); let owner = CameraRecoveryOwner(); var cancellations = 0; var restarts = 0; var observed: [CameraRecoveryState] = []
        owner.onStateChange = { state, _ in observed.append(state) }; _ = owner.addStateObserver { state, _ in observed.append(state) }; owner.setInFlightCancellation { cancellations += 1 }; owner.setSessionRestart { restarts += 1 }; owner.register(session: session, notificationCenter: center); owner.register(session: session, notificationCenter: center); XCTAssertEqual(owner.registrationCount, 1)
        owner.handle(.permission(.denied)); XCTAssertEqual(owner.machine.state, .denied); owner.handle(.permission(.authorized)); owner.handle(.started); owner.handle(.interruption); XCTAssertEqual(cancellations, 1); owner.handle(.interruptionEnded); XCTAssertEqual(restarts, 1); owner.handle(.restartSucceeded); owner.handle(.runtimeError); XCTAssertEqual(cancellations, 2); XCTAssertEqual(restarts, 2); XCTAssertTrue(observed.contains(.running)); owner.unregister(notificationCenter: center)
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider())); vm.cameraRecoveryOwner.handle(.permission(.denied)); XCTAssertEqual(vm.cameraRecoveryState, .denied)
    }

    @MainActor
    func testCameraRecoveryOwnerTimesOutAnUnendedInterruptionAndRetriesOnRequest() {
        var scheduled: [(TimeInterval, @MainActor @Sendable () -> Void)] = []
        var restarts = 0; var messages: [String] = []
        let owner = CameraRecoveryOwner(interruptionTimeout: 6, scheduler: { seconds, action in scheduled.append((seconds, action)) })
        owner.onStateChange = { _, message in messages.append(message) }
        owner.setSessionRestart { restarts += 1 }
        owner.handle(.permission(.authorized)); owner.handle(.started)
        owner.handle(.interruption)
        XCTAssertEqual(scheduled.count, 1); XCTAssertEqual(scheduled.first?.0, 6)
        XCTAssertEqual(owner.machine.state, .interrupted)
        owner.handle(.interruptionEnded); XCTAssertEqual(restarts, 1)
        XCTAssertEqual(scheduled.count, 2)
        owner.handle(.restartSucceeded)
        scheduled.removeFirst().1()
        scheduled.removeFirst().1()
        XCTAssertEqual(owner.machine.state, .running)
        owner.handle(.interruption); owner.handle(.interruption)
        scheduled.removeFirst().1()
        XCTAssertEqual(owner.machine.state, .interrupted)
        scheduled.removeFirst().1()
        XCTAssertEqual(owner.machine.state, .blocked)
        XCTAssertEqual(messages.last, owner.machine.userMessage)
        XCTAssertTrue(owner.machine.userMessage.contains("Retry camera"))
        owner.retry(); XCTAssertEqual(restarts, 2); XCTAssertEqual(owner.machine.state, .restarting)
        owner.retry(); XCTAssertEqual(restarts, 2)
        owner.handle(.restartSucceeded); XCTAssertEqual(owner.machine.state, .running)
    }

    @MainActor
    func testCameraRecoveryOwnerBoundsEveryRestartWaitSoRetryCannotHang() {
        var scheduled: [@MainActor @Sendable () -> Void] = []
        var triggers: [CameraRecoverySignal] = []
        let owner = CameraRecoveryOwner(interruptionTimeout: 6, scheduler: { _, action in scheduled.append(action) })
        owner.setSessionRestart { if let trigger = owner.restartTrigger { triggers.append(trigger) } }
        owner.handle(.started)
        owner.handle(.runtimeError)
        XCTAssertEqual(owner.machine.state, .restarting); XCTAssertEqual(scheduled.count, 1)
        scheduled.removeFirst()()
        XCTAssertEqual(owner.machine.state, .blocked)
        owner.retry()
        XCTAssertEqual(owner.machine.state, .restarting); XCTAssertEqual(scheduled.count, 1)
        scheduled.removeFirst()()
        XCTAssertEqual(owner.machine.state, .blocked)
        XCTAssertTrue(owner.machine.userMessage.contains("Retry camera"))
        owner.retry(); owner.handle(.restartSucceeded)
        scheduled.removeFirst()()
        XCTAssertEqual(owner.machine.state, .running)
        XCTAssertEqual(triggers, [.runtimeError, .retry, .retry])
        owner.handle(.restartFailed)
        XCTAssertEqual(owner.machine.state, .restarting); XCTAssertEqual(scheduled.count, 1)
        scheduled.removeFirst()()
        XCTAssertEqual(owner.machine.state, .blocked)
    }

    @MainActor
    func testPL0073PhysicalFocusAdapterSeamCoversDeviceSelectionStabilityLockAndRuntime() throws {
        let lens = CameraLensIdentity(identifier: "selected", position: .back, kind: .wideAngle); let selected = FakeCameraDeviceControlDriver(uniqueID: "selected"); let wrong = FakeCameraDeviceControlDriver(uniqueID: "other"); let coordinator = CameraDeviceConfigurationCoordinator(driver: selected, selectedLens: lens)
        XCTAssertThrowsError(try AVFoundationFocusAdapter.configure(driver: wrong, point: nil, coordinator: coordinator)) { XCTAssertEqual($0 as? CameraConfigurationError, .nonSelectedDevice) }
        XCTAssertEqual(try AVFoundationFocusAdapter.configure(driver: selected, point: CGPoint(x: 0.5, y: 0.5), coordinator: coordinator), .focusing); XCTAssertEqual(selected.focusMode, .continuousAutoFocus); XCTAssertEqual(selected.maximumConfigurationDepth, 1)
        selected.isAdjustingFocus = true; XCTAssertEqual(try AVFoundationFocusAdapter.observe(driver: selected, coordinator: coordinator), .focusing); XCTAssertThrowsError(try AVFoundationFocusAdapter.lock(driver: selected, coordinator: coordinator)) { XCTAssertEqual($0 as? CameraConfigurationError, .stabilizationRequired) }
        selected.isAdjustingFocus = false; XCTAssertEqual(try AVFoundationFocusAdapter.observe(driver: selected, coordinator: coordinator), .continuous); XCTAssertEqual(try AVFoundationFocusAdapter.lock(driver: selected, coordinator: coordinator), .locked); XCTAssertEqual(selected.focusMode, .locked)
        let composition = AVFoundationCameraControlComposition(driver: selected, selectedLens: lens); let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider())); vm.bindCameraControls(composition.controls); composition.configureFocus(); XCTAssertEqual(vm.controls.state.focus, .focusing); composition.observeFocus(); XCTAssertEqual(vm.controls.state.focus, .continuous)
    }

    @MainActor
    func testPL0074PhysicalExposureAdapterSeamClampsSerializesPropagatesAndPersists() throws {
        let lens = CameraLensIdentity(identifier: "selected", position: .back, kind: .wideAngle); let selected = FakeCameraDeviceControlDriver(uniqueID: "selected"); let wrong = FakeCameraDeviceControlDriver(uniqueID: "other"); let coordinator = CameraDeviceConfigurationCoordinator(driver: selected, selectedLens: lens)
        XCTAssertThrowsError(try AVFoundationExposureAdapter.configure(driver: wrong, bias: 0, coordinator: coordinator)) { XCTAssertEqual($0 as? CameraConfigurationError, .nonSelectedDevice) }
        XCTAssertEqual(try AVFoundationExposureAdapter.configure(driver: selected, bias: 99, coordinator: coordinator), .metering); XCTAssertEqual(selected.exposureTargetBias, selected.maxExposureTargetBias); XCTAssertEqual(selected.exposureMode, .continuousAutoExposure); XCTAssertEqual(selected.maximumConfigurationDepth, 1); XCTAssertEqual(try AVFoundationExposureAdapter.lock(driver: selected, coordinator: coordinator), .locked); XCTAssertEqual(selected.exposureMode, .locked)
        let composition = AVFoundationCameraControlComposition(driver: selected, selectedLens: lens); let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider())); vm.bindCameraControls(composition.controls); composition.configureExposure(bias: -99); XCTAssertEqual(vm.controls.state.exposure, .metering); XCTAssertEqual(selected.exposureTargetBias, selected.minExposureTargetBias)
        let base = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date()); let accepted = try composition.acceptedMetadata(base); XCTAssertEqual(accepted.exposureSeconds.status, .available); XCTAssertEqual(accepted.exposureSeconds.value, selected.exposureDurationSeconds); XCTAssertEqual(accepted.iso.value, Double(selected.iso)); XCTAssertEqual(accepted.exposureSeconds.source, "device_api")
    }

    @MainActor
    func testPL0075PhysicalWhiteBalanceAdapterSeamStabilizesLocksObservesAndPersists() throws {
        let lens = CameraLensIdentity(identifier: "selected", position: .back, kind: .wideAngle); let selected = FakeCameraDeviceControlDriver(uniqueID: "selected"); let wrong = FakeCameraDeviceControlDriver(uniqueID: "other"); let coordinator = CameraDeviceConfigurationCoordinator(driver: selected, selectedLens: lens)
        XCTAssertThrowsError(try AVFoundationWhiteBalanceAdapter.configure(driver: wrong, coordinator: coordinator)) { XCTAssertEqual($0 as? CameraConfigurationError, .nonSelectedDevice) }
        XCTAssertEqual(try AVFoundationWhiteBalanceAdapter.configure(driver: selected, coordinator: coordinator), .stabilizing); XCTAssertEqual(selected.whiteBalanceMode, .continuousAutoWhiteBalance); selected.isAdjustingWhiteBalance = true; XCTAssertEqual(try AVFoundationWhiteBalanceAdapter.observe(driver: selected, coordinator: coordinator), .stabilizing); XCTAssertThrowsError(try AVFoundationWhiteBalanceAdapter.lock(driver: selected, coordinator: coordinator)) { XCTAssertEqual($0 as? CameraConfigurationError, .stabilizationRequired) }
        selected.isAdjustingWhiteBalance = false; XCTAssertEqual(try AVFoundationWhiteBalanceAdapter.observe(driver: selected, coordinator: coordinator), .stabilizing); XCTAssertEqual(try AVFoundationWhiteBalanceAdapter.lock(driver: selected, coordinator: coordinator), .locked); XCTAssertEqual(selected.whiteBalanceMode, .locked); XCTAssertEqual(AVFoundationWhiteBalanceAdapter.observedTemperatureKelvin(driver: selected)?.temperatureKelvin, 4500)
        let composition = AVFoundationCameraControlComposition(driver: selected, selectedLens: lens); let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider())); vm.bindCameraControls(composition.controls); composition.configureWhiteBalance(); XCTAssertEqual(vm.controls.state.whiteBalance, .stabilizing); composition.observeWhiteBalance(); XCTAssertEqual(vm.controls.state.whiteBalance, .stabilizing); composition.lockWhiteBalance(); XCTAssertEqual(vm.controls.state.whiteBalance, .locked)
        let base = PhotoCaptureMetadata(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: "portrait", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date()); let accepted = try composition.acceptedMetadata(base); XCTAssertEqual(accepted.whiteBalanceKelvin.status, .available); XCTAssertEqual(accepted.whiteBalanceKelvin.value, 4500); XCTAssertEqual(accepted.whiteBalanceKelvin.unit, "K"); XCTAssertEqual(accepted.whiteBalanceKelvin.source, "device_api")
    }
    #endif

    func testPL0086DiagnosticsExactLimitAndRealisticPrivacyBoundary() throws {
        let pose = AlignedPose(sample: PoseSample(timestamp: 1, transform: CoordinateTransform.identity.values, tracking: .normal), delta: 0, status: "available"); let record = PoseDiagnosticRecord(captureID: "C:\\Users\\Alice\\private\\capture", captureTimestamp: 1, pose: pose, motion: nil, epoch: 0); XCTAssertNoThrow(try PoseDiagnosticsExporter.encode(records: [record], maximumRecords: 1)); XCTAssertThrowsError(try PoseDiagnosticsExporter.encode(records: [record, record], maximumRecords: 1)); let text = String(decoding: try PoseDiagnosticsExporter.encode(records: [record]), as: UTF8.self); XCTAssertFalse(text.contains("Alice")); XCTAssertFalse(text.contains("private"))
    }

    func testPL0087NewScanCallbackCoordinatorCallsStartExactlyOnce() {
        var workflow = NewScanWorkflowModel(); var callbacks = 0; XCTAssertFalse(NewScanActionCoordinator.start(workflow: &workflow, name: "", type: .bottle, mode: .freehand, notes: "", onStart: { _ in callbacks += 1 })); XCTAssertEqual(callbacks, 0); XCTAssertTrue(NewScanActionCoordinator.start(workflow: &workflow, name: "Bottle", type: .bottle, mode: .guidedOrbit, notes: "", onStart: { _ in callbacks += 1 })); XCTAssertEqual(callbacks, 1); NewScanActionCoordinator.cancel(workflow: &workflow); XCTAssertEqual(callbacks, 1)
    }

    func testPL0088TransactionRecoveryRollsBackPartialFinalMoves() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let layout = SessionStorageLayout(root: root, sessionID: "tx"); let store = ScanSessionStore(layout: layout); try await store.create(NewScanDraft(sessionID: "tx", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let tx = layout.temporary.appendingPathComponent(".txn-crash", isDirectory: true); try FileManager.default.createDirectory(at: tx, withIntermediateDirectories: true); let oldState = try Data(contentsOf: layout.state); try oldState.write(to: tx.appendingPathComponent("previous-state.json")); try Data([1]).write(to: tx.appendingPathComponent("p.heic")); let record = AcceptedCaptureRecord(captureID: "p", sequence: 0, sourceFilename: "p.heic", metadataFilename: "p.json"); try JSONEncoder().encode(record).write(to: tx.appendingPathComponent("p.json")); try JSONEncoder().encode(PersistedSessionState(sessionID: "tx", nextSequence: 1, epoch: 0, acceptedIDs: ["p"])).write(to: tx.appendingPathComponent("state.json")); try JSONEncoder().encode(SessionTransactionMarker(captureID: "p", sourceFilename: "p.heic", recordFilename: "p.json", stage: .recordCommitted)).write(to: tx.appendingPathComponent("marker.json")); try FileManager.default.moveItem(at: tx.appendingPathComponent("p.heic"), to: layout.images.appendingPathComponent("p.heic")); if case .resumable(let recovered) = try await store.reopen(requiredSourceIDs: []) { XCTAssertTrue(recovered.acceptedIDs.isEmpty) } else { XCTFail("rollback should leave a clean resumable session") }; XCTAssertFalse(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("p.heic").path))
    }

    func testPL0088EveryTransactionFailureStageRecoversCleanPreCaptureState() async throws {
        let stages = ["transaction.prepare", "transaction.sourceStage", "transaction.recordStage", "transaction.stateStage", "transaction.sourceCommit", "transaction.recordCommit", "transaction.stateCommit"]
        for stage in stages {
            let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
            let layout = SessionStorageLayout(root: root, sessionID: "stage"); let store = ScanSessionStore(layout: layout, failureInjector: { $0 == stage }); try await store.create(NewScanDraft(sessionID: "stage", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
            let record = AcceptedCaptureRecord(captureID: "capture", sequence: 0, sourceFilename: "capture.heic", metadataFilename: "capture.json"); let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "stage", nextSequence: 1, epoch: 0, acceptedIDs: ["capture"]))
            do { try await store.storeAcceptedCapture(source: Data([1, 2]), record: record, metadata: try JSONEncoder().encode(record), state: state); XCTFail("injected stage must fail: \(stage)") } catch { }
            if case .resumable(let recovered) = try await store.reopen(requiredSourceIDs: []) { XCTAssertTrue(recovered.acceptedIDs.isEmpty, stage); XCTAssertFalse(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("capture.heic").path)); XCTAssertFalse(FileManager.default.fileExists(atPath: layout.photoRecords.appendingPathComponent("capture.json").path)) } else { XCTFail("stage must recover cleanly: \(stage)") }
        }
        let malformedRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: malformedRoot) }; let malformedLayout = SessionStorageLayout(root: malformedRoot, sessionID: "malformed"); let malformedStore = ScanSessionStore(layout: malformedLayout); try await malformedStore.create(NewScanDraft(sessionID: "malformed", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let malformedTxn = malformedLayout.temporary.appendingPathComponent(".txn-malformed", isDirectory: true); try FileManager.default.createDirectory(at: malformedTxn, withIntermediateDirectories: true); try Data("not-json".utf8).write(to: malformedTxn.appendingPathComponent("marker.json")); do { _ = try await malformedStore.reopen(requiredSourceIDs: []); XCTFail("malformed marker must surface") } catch { XCTAssertEqual(error as? SessionStorageError, .interruptedWrite) }
    }

    func testPL0089GalleryFailureRestoresFilesStateAndAudit() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let layout = SessionStorageLayout(root: root, sessionID: "gallery"); let session = ScanSessionStore(layout: layout); try await session.create(NewScanDraft(sessionID: "gallery", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let record = AcceptedCaptureRecord(captureID: "a", sequence: 0, sourceFilename: "a.heic", metadataFilename: "a.json"); try await session.storeAcceptedCapture(source: Data([1]), record: record, metadata: Data("{}".utf8), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "gallery", nextSequence: 1, epoch: 0, acceptedIDs: ["a"]))); let failing = SessionGalleryStore(layout: layout, failureInjector: { $0 == "mutation.auditCommit" }); do { try await failing.delete(id: "a", confirmed: true); XCTFail("failed gallery mutation must throw") } catch { XCTAssertEqual(error as? SessionStorageError, .interruptedWrite) }; XCTAssertTrue(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("a.heic").path)); XCTAssertEqual(try JSONDecoder().decode(PersistedSessionState.self, from: Data(contentsOf: layout.state)).acceptedIDs, ["a"])
    }

    func testPL0089RetakeCallbackAndDeleteRetakeFailureStagesRollbackCoherently() async throws {
        let stages = ["retake.source", "retake.record", "mutation.stateStage", "mutation.auditStage", "mutation.stateCommit", "mutation.auditCommit", "retake.remove.a.heic"]
        for stage in stages {
            let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let layout = SessionStorageLayout(root: root, sessionID: "gallery"); let session = ScanSessionStore(layout: layout); try await session.create(NewScanDraft(sessionID: "gallery", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); let old = AcceptedCaptureRecord(captureID: "a", sequence: 0, sourceFilename: "a.heic", metadataFilename: "a.json"); try await session.storeAcceptedCapture(source: Data([1]), record: old, metadata: try JSONEncoder().encode(old), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "gallery", nextSequence: 1, epoch: 0, acceptedIDs: ["a"]))); try Data([9]).write(to: layout.previews.appendingPathComponent("a-thumbnail.jpg")); let failing = SessionGalleryStore(layout: layout, failureInjector: { $0 == stage }); let entry = try await failing.load().first!; let replacement = AcceptedCaptureRecord(captureID: "b", sequence: 1, sourceFilename: "b.heic", metadataFilename: "b.json"); let callback: (GalleryEntry) async throws -> RetakeCapturePayload = { _ in RetakeCapturePayload(source: Data([2]), record: replacement, metadata: try JSONEncoder().encode(replacement)) }; let payload = try await callback(entry); do { try await failing.retake(replacing: entry.id, source: payload.source, record: payload.record, metadata: payload.metadata); XCTFail("injected retake stage must fail: \(stage)") } catch { }; XCTAssertTrue(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("a.heic").path)); XCTAssertFalse(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("b.heic").path)); XCTAssertEqual(try JSONDecoder().decode(PersistedSessionState.self, from: Data(contentsOf: layout.state)).acceptedIDs, ["a"])
        }
        let missingRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: missingRoot) }; try FileManager.default.createDirectory(at: missingRoot, withIntermediateDirectories: true); let missingCandidate = SessionResumeCandidate(id: "missing", draft: nil, disposition: .resumable, state: nil); let missingReport = try await SafeSessionDeleter().deleteDetailed(plan: SessionDeletionPlan(root: missingRoot, candidate: missingCandidate), confirmed: true); XCTAssertEqual(missingReport.failures, ["missing_session"])
    }

    func testPL0091FinalizationFailureLeavesFreshDestinationAbsent() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true); let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))])); let image = Data([1]); let manifest = try JSONSerialization.data(withJSONObject: ["schema_version": "1.0.0", "capture_id": "s", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]]); let destination = root.appendingPathComponent("fresh.packscan"); XCTAssertThrowsError(try SessionFinalizer(failureInjector: { $0 == "finalization.record" }).finalize(FinalizationInput(manifest: manifest, payloads: ["metadata/photos.json": metadata, "images/p.heic": image], destination: destination, sessionRoot: root))); XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path)); XCTAssertFalse(FileManager.default.fileExists(atPath: root.appendingPathComponent("finalization.json").path))
    }

    func testPL0092HistoryRejectsForeignAndMissingExportedPackage() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let layout = SessionStorageLayout(root: root, sessionID: "history"); try FileManager.default.createDirectory(at: layout.previews, withIntermediateDirectories: true); try Data([1]).write(to: layout.previews.appendingPathComponent("preview.jpg")); try JSONEncoder().encode(NewScanDraft(sessionID: "history", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)).write(to: layout.metadata); try JSONEncoder().encode(SessionFinalizationRecord(sessionID: "foreign", state: .exported, packagePath: root.appendingPathComponent("missing.packscan").path)).write(to: layout.finalization); let entries = await LocalScanHistoryStore(root: root).load(); XCTAssertEqual(entries.first?.degradedReason, "invalid_finalization_identity")
    }

    func testPL0092ClosedFinalizationStateAndRealFinalizerTransition() async throws {
        let unknown = Data("{\"sessionID\":\"s\",\"state\":\"unknown\"}".utf8); XCTAssertNil(try? JSONDecoder().decode(SessionFinalizationRecord.self, from: unknown))
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let sessionRoot = root.appendingPathComponent("real"); try FileManager.default.createDirectory(at: sessionRoot.appendingPathComponent("previews"), withIntermediateDirectories: true); try Data([1]).write(to: sessionRoot.appendingPathComponent("previews/preview.jpg")); try JSONEncoder().encode(NewScanDraft(sessionID: "real", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)).write(to: sessionRoot.appendingPathComponent("metadata.json")); try JSONEncoder().encode(SessionFinalizationRecord(sessionID: "real", state: .inProgress)).write(to: sessionRoot.appendingPathComponent("finalization.json"))
        let metadata = try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))])); let image = Data([1]); let payloads = ["metadata/photos.json": metadata, "images/p.heic": image]; let manifest = try JSONSerialization.data(withJSONObject: ["schema_version": "1.0.0", "capture_id": "real", "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization], "payloads": [["path": "metadata/photos.json", "kind": "photo_metadata", "required": true, "authority": "source", "size_bytes": metadata.count, "sha256": SourceIntegrity.digest(metadata)], ["path": "images/p.heic", "kind": "image", "required": true, "authority": "source", "size_bytes": image.count, "sha256": SourceIntegrity.digest(image)]]]); let destination = root.appendingPathComponent("real.packscan"); try SessionFinalizer().finalize(FinalizationInput(manifest: manifest, payloads: payloads, destination: destination, sessionRoot: sessionRoot)); let history = await LocalScanHistoryStore(root: root).load(); XCTAssertEqual(history.first?.exportState, "exported"); XCTAssertEqual(history.first?.degradedReason, nil); XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
        let corruptRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: corruptRoot) }; let corruptSession = corruptRoot.appendingPathComponent("corrupt"); try FileManager.default.createDirectory(at: corruptSession.appendingPathComponent("previews"), withIntermediateDirectories: true); try Data([1]).write(to: corruptSession.appendingPathComponent("previews/preview.jpg")); try JSONEncoder().encode(NewScanDraft(sessionID: "corrupt", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)).write(to: corruptSession.appendingPathComponent("metadata.json")); try Data("{\"state\":\"unknown\"}".utf8).write(to: corruptSession.appendingPathComponent("finalization.json")); let corruptHistory = await LocalScanHistoryStore(root: corruptRoot).load(); XCTAssertEqual(corruptHistory.first?.degradedReason, "corrupt_finalization")
    }

    func testPL0119ProductionFinalizeActionUsesCanonicalAcceptedSessionAndLeavesMissingAuthorityUnexported() async throws {
        func photoMetadata() throws -> Data {
            try JSONEncoder().encode(PackScanPhotoMetadataDocument(photos: [PackScanPhotoMetadataWire(photoID: "p", imagePath: "images/p.heic", sequence: 0, originalFilename: "p.heic", pixelDimensions: CaptureDimensions(width: 1, height: 1), orientation: PackScanOrientation(value: .unknown, source: .unknown), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))]))
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "active"); let store = ScanSessionStore(layout: layout); try await store.create(NewScanDraft(sessionID: "active", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let record = AcceptedCaptureRecord(captureID: "p", sequence: 0, sourceFilename: "p.heic", metadataFilename: "p.json"); let recordData = try JSONEncoder().encode(record)
        try await store.storeAcceptedCapture(source: Data([1, 2, 3]), record: record, metadata: recordData, state: try JSONEncoder().encode(PersistedSessionState(sessionID: "active", nextSequence: 1, epoch: 0, acceptedIDs: ["p"])))
        try FileManager.default.createDirectory(at: layout.photoMetadata.deletingLastPathComponent(), withIntermediateDirectories: true); try photoMetadata().write(to: layout.photoMetadata); try Data([1]).write(to: layout.previews.appendingPathComponent("p-thumbnail.jpg"))
        let destination = root.appendingPathComponent("exports/active.packscan"); let finalization = try await ProductionScanFinalizeAction(root: root).finalize(sessionID: "active", destination: destination)
        XCTAssertEqual(finalization.state, .exported); XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
        let again = try await ProductionScanFinalizeAction(root: root).finalizeReportingOutcome(sessionID: "active", destination: destination); XCTAssertEqual(again.outcome, .alreadyFinalized); XCTAssertEqual(again.record, finalization)
        let exportedHistory = await LocalScanHistoryStore(root: root).load(); XCTAssertEqual(exportedHistory.first?.exportState, "exported"); XCTAssertNoThrow(try PackScanShareCoordinator().eligiblePackage(at: destination, finalization: finalization))

        let missingRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: missingRoot) }; let missingLayout = SessionStorageLayout(root: missingRoot, sessionID: "missing"); let missingStore = ScanSessionStore(layout: missingLayout); try await missingStore.create(NewScanDraft(sessionID: "missing", packageName: "Bottle", packageType: .bottle, captureMode: .freehand)); try await missingStore.storeAcceptedCapture(source: Data([1]), record: record, metadata: recordData, state: try JSONEncoder().encode(PersistedSessionState(sessionID: "missing", nextSequence: 1, epoch: 0, acceptedIDs: ["p"]))); try Data([1]).write(to: missingLayout.previews.appendingPathComponent("p-thumbnail.jpg")); let missingDestination = missingRoot.appendingPathComponent("exports/missing.packscan"); do { _ = try await ProductionScanFinalizeAction(root: missingRoot).finalize(sessionID: "missing", destination: missingDestination); XCTFail("missing photo metadata must not export") } catch { }; XCTAssertFalse(FileManager.default.fileExists(atPath: missingDestination.path)); let missingHistory = await LocalScanHistoryStore(root: missingRoot).load(); XCTAssertEqual(missingHistory.first?.exportState, "in_progress")
    }

    func testPL0093DeletionAPIThrowsOnPartialFailure() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let session = root.appendingPathComponent("s1"); try FileManager.default.createDirectory(at: session, withIntermediateDirectories: true); let candidate = SessionResumeCandidate(id: "s1", draft: nil, disposition: .resumable, state: nil); let deleter = SafeSessionDeleter(failureInjector: { _ in true }); do { try await deleter.delete(plan: SessionDeletionPlan(root: root, candidate: candidate), confirmed: true); XCTFail("partial delete must throw") } catch { XCTAssertEqual(error as? DeletionError, .partialFailure) }
    }

    func testPL0093MissingSessionAndHistoryIndexFailuresNeverReportSuccess() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let missing = SessionResumeCandidate(id: "missing", draft: nil, disposition: .resumable, state: nil); do { try await SafeSessionDeleter().delete(plan: SessionDeletionPlan(root: root, candidate: missing), confirmed: true); XCTFail("missing session must not report success") } catch { XCTAssertEqual(error as? DeletionError, .partialFailure) }
        let session = root.appendingPathComponent("s2"); try FileManager.default.createDirectory(at: session, withIntermediateDirectories: true); let history = root.appendingPathComponent("history.json"); let entry = ScanHistoryEntry(id: "s2", packageName: "Bottle", packageType: .bottle, date: Date(), previewPath: nil, exportState: "in_progress"); try JSONEncoder().encode([entry]).write(to: history); let candidate = SessionResumeCandidate(id: "s2", draft: nil, disposition: .resumable, state: nil); let failing = SafeSessionDeleter(failureInjector: { $0 == history.path }); let report = try await failing.deleteDetailed(plan: SessionDeletionPlan(root: root, candidate: candidate), confirmed: true, historyIndex: history); XCTAssertEqual(report.failures, [history.path]); XCTAssertFalse(FileManager.default.fileExists(atPath: session.path)); do { try await failing.delete(plan: SessionDeletionPlan(root: root, candidate: candidate), confirmed: true); XCTFail("history failure must not report success") } catch { XCTAssertEqual(error as? DeletionError, .partialFailure) }
    }

    func testPL0093RealSymlinkEscapeIsRejectedBeforeDeletion() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }; let session = root.appendingPathComponent("s1"); let outside = root.deletingLastPathComponent().appendingPathComponent("packlab-outside-\(UUID().uuidString)"); try FileManager.default.createDirectory(at: session, withIntermediateDirectories: true); try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true); let link = session.appendingPathComponent("linked"); do { try FileManager.default.createSymbolicLink(at: link, withDestinationURL: outside) } catch { throw XCTSkip("symlinks unavailable on this test host") }; let candidate = SessionResumeCandidate(id: "s1", draft: nil, disposition: .resumable, state: nil); XCTAssertThrowsError(try SessionDeletionPlan(root: root, candidate: candidate).validate(confirmed: true)) { XCTAssertEqual($0 as? DeletionError, .symlinkEscape) }
    }

    func testPL0094SharpnessIsDimensionStableAndHasExplicitBands() {
        let sharpPixels = (0..<64).flatMap { y in (0..<64).map { x in ((x + y) % 2 == 0) ? 1.0 : 0.0 } }
        let resizedPixels = (0..<128).flatMap { y in (0..<128).map { x in ((x / 2 + y / 2) % 2 == 0) ? 1.0 : 0.0 } }
        let sharp = SharpnessAnalyzer.analyze(QualityImageFrame(width: 64, height: 64, luminance: sharpPixels))
        let resized = SharpnessAnalyzer.analyze(QualityImageFrame(width: 128, height: 128, luminance: resizedPixels))
        XCTAssertEqual(sharp.band, .accept)
        XCTAssertEqual(resized.band, sharp.band)
        XCTAssertNotNil(sharp.normalizedLaplacianVariance)
        XCTAssertEqual(SharpnessAnalyzer.analyze(.unavailable).band, .unavailable)
    }

    func testPL0094SharpnessBoundariesAndProvisionalCalibration() {
        let thresholds = SharpnessThresholds(acceptMinimum: 0.018, warnMinimum: 0.006)
        XCTAssertEqual(SharpnessCalibrationHarness.suggestThresholds(from: [SharpnessCalibrationSample(label: .blurred, metric: 0.002), SharpnessCalibrationSample(label: .usable, metric: 0.008), SharpnessCalibrationSample(label: .sharp, metric: 0.02)]).calibrationStatus, "provisional_test_calibrated")
        XCTAssertEqual(thresholds.warnMinimum, 0.006)
        XCTAssertEqual(SharpnessThresholds(acceptMinimum: 0.01, warnMinimum: 0.2).warnMinimum, 0.01)

        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: thresholds.acceptMinimum, sampleCount: 10, thresholds: thresholds).band, .accept)
        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: thresholds.warnMinimum, sampleCount: 10, thresholds: thresholds).band, .warn)
        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: thresholds.warnMinimum.nextDown, sampleCount: 10, thresholds: thresholds).band, .reject)
        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: thresholds.acceptMinimum.nextDown, sampleCount: 10, thresholds: thresholds).band, .warn)
    }

    func testPL0094SharpnessFrameFixturesProduceWarnAndRejectBands() {
        var warnPixels: [Double] = []
        for _ in 0..<48 { for x in 0..<48 { warnPixels.append(0.5 + 0.5 * sin(2 * Double.pi * Double(x) / 6.0)) } }
        let warn = SharpnessAnalyzer.analyze(QualityImageFrame(width: 48, height: 48, luminance: warnPixels))
        let reject = SharpnessAnalyzer.analyze(QualityImageFrame(width: 48, height: 48, luminance: [Double](repeating: 0.5, count: 48 * 48)))
        XCTAssertEqual(warn.band, SharpnessBand.warn)
        XCTAssertEqual(warn.reasonCode, "sharpness_warn")
        XCTAssertEqual(reject.band, .reject)
        XCTAssertEqual(reject.reasonCode, "sharpness_reject")
    }

    func testPL0094CandidateRuntimeUsesSelectedPresetAndPropagatesAllQualityMetrics() {
        let frame = QualityImageFrame(width: 8, height: 8, luminance: (0..<64).map { (($0 / 8 + $0 % 8) % 2 == 0) ? 0.2 : 0.8 }, objectMask: (0..<64).map { index in let x = index % 8; let y = index / 8; return (2...5).contains(x) && (2...5).contains(y) })
        let input = M04CandidateFrameInput(sessionID: "session", captureID: "candidate", sequence: 3, monotonicTimestamp: 10, frame: frame)
        let evaluation = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.glossyPET).evaluate(input)
        XCTAssertEqual(evaluation.input.captureID, "candidate")
        XCTAssertEqual(evaluation.quality.metrics.highlightClipping, LuminanceClippingAnalyzer.highlight(frame, thresholds: PackagingPresetCatalog.glossyPET.quality.highlight))
        XCTAssertNotEqual(evaluation.quality.metrics.sharpness.reasonCode, "sharpness_(band.rawValue)")
        XCTAssertTrue(["sharpness_accept", "sharpness_warn", "sharpness_reject"].contains(evaluation.quality.metrics.sharpness.reasonCode))
    }

    func testPL0095MotionBlurUsesMonotonicBindingAndExplainsUnavailableMotion() {
        let blurred = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.001, sampleCount: 10, band: .reject, reasonCode: "sharpness_reject")
        let lowMotion = MotionCaptureBinding(captureID: "c1", captureTimestamp: 10, sample: MotionSampleRecord(monotonicTimestamp: 10, attitude: [0, 0, 0, 1], rotationRate: [0.1, 0, 0]), delta: 0, status: "available")
        let highMotion = MotionCaptureBinding(captureID: "c2", captureTimestamp: 20, sample: MotionSampleRecord(monotonicTimestamp: 20, attitude: [0, 0, 0, 1], rotationRate: [2, 0, 0]), delta: 0, status: "available")
        XCTAssertEqual(MotionBlurAnalyzer.analyze(sharpness: blurred, motion: lowMotion).reasons, ["image_blur_low_motion"])
        XCTAssertEqual(MotionBlurAnalyzer.analyze(sharpness: blurred, motion: highMotion).risk, .highRisk)
        XCTAssertEqual(MotionBlurAnalyzer.analyze(sharpness: blurred, motion: nil).reasons, ["image_blur_motion_unavailable"])
        let stale = MotionCaptureBinding(captureID: "c3", captureTimestamp: 30, sample: nil, delta: 1, status: "stale")
        XCTAssertEqual(MotionBlurAnalyzer.analyze(sharpness: SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept"), motion: stale).availability, .stale)
    }

    func testPL0095CandidateRuntimePublishesAlignedMotionWarningsAndHighRisk() {
        let sharpFrame = QualityImageFrame(width: 64, height: 64, luminance: (0..<64).flatMap { y in (0..<64).map { x in ((x + y) % 2 == 0) ? 0.8 : 0.2 } }, objectMask: (0..<64).flatMap { y in (0..<64).map { x in (16..<48).contains(x) && (16..<48).contains(y) } })
        let blurredFrame = QualityImageFrame(width: 64, height: 64, luminance: [Double](repeating: 0.5, count: 64 * 64))
        let sharpRuntime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        let missing = sharpRuntime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "missing", sequence: 0, monotonicTimestamp: 10, frame: sharpFrame))
        XCTAssertEqual(missing.quality.decision, .accept)
        XCTAssertEqual(missing.quality.metrics.motionBlur.risk, .unavailable)
        XCTAssertTrue(missing.quality.warnings.contains("motion_unavailable"))

        let low = MotionCaptureBinding(captureID: "low", captureTimestamp: 10, sample: MotionSampleRecord(monotonicTimestamp: 10, attitude: [0, 0, 0, 1], rotationRate: [0.35, 0, 0]), delta: 0, status: "available")
        let high = MotionCaptureBinding(captureID: "high", captureTimestamp: 10, sample: MotionSampleRecord(monotonicTimestamp: 10, attitude: [0, 0, 0, 1], rotationRate: [1.2, 0, 0]), delta: 0, status: "available")
        let stale = MotionCaptureBinding(captureID: "stale", captureTimestamp: 10, sample: nil, delta: 1, status: "stale")
        let lowResult = sharpRuntime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "low", sequence: 1, monotonicTimestamp: 10, frame: blurredFrame, motion: low))
        let highResult = sharpRuntime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "high", sequence: 2, monotonicTimestamp: 10, frame: blurredFrame, motion: high))
        let staleResult = sharpRuntime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "stale", sequence: 3, monotonicTimestamp: 10, frame: sharpFrame, motion: stale))
        XCTAssertEqual(lowResult.quality.metrics.motionBlur.reasons, ["image_blur_low_motion"])
        XCTAssertEqual(highResult.quality.metrics.motionBlur.risk, .highRisk)
        XCTAssertEqual(highResult.quality.decision, .reject)
        XCTAssertTrue(staleResult.quality.warnings.contains("image_blur_motion_stale") == false)
        XCTAssertTrue(staleResult.quality.warnings.contains("motion_stale"))
    }

    func testPL0096HighlightClippingToleratesLocalizedSpecularPixelsAndRejectsBroadClipping() {
        let localized = [Double](repeating: 0.5, count: 99) + [1.0]
        let localizedMetric = LuminanceClippingAnalyzer.highlight(QualityImageFrame(width: 10, height: 10, luminance: localized, objectMask: [Bool](repeating: true, count: 100)))
        XCTAssertEqual(localizedMetric.band, .pass)
        XCTAssertEqual(localizedMetric.clippedPixelCount, 1)
        let broad = [Double](repeating: 1.0, count: 25) + [Double](repeating: 0.5, count: 75)
        let broadMetric = LuminanceClippingAnalyzer.highlight(QualityImageFrame(width: 10, height: 10, luminance: broad, objectMask: [Bool](repeating: true, count: 100)))
        XCTAssertEqual(broadMetric.band, .reject)
        XCTAssertEqual(LuminanceClippingAnalyzer.highlight(.unavailable).band, .unavailable)
    }

    func testPL0096HighlightThresholdBoundaryIsDeterministic() {
        let thresholds = ClippingThresholds(luminanceCutoff: 0.98, toleratedFraction: 0.10, warningFraction: 0.20, rejectFraction: 0.30)
        let zero = LuminanceClippingAnalyzer.highlight(QualityImageFrame(width: 10, height: 1, luminance: [Double](repeating: 0.5, count: 10), objectMask: [Bool](repeating: true, count: 10)), thresholds: thresholds)
        XCTAssertEqual(zero.band, .pass)
        XCTAssertTrue(zero.reasons.contains("highlight_clipping_within_tolerance"))
        let atWarning = [Double](repeating: 1.0, count: 2) + [Double](repeating: 0.5, count: 8)
        let warning = LuminanceClippingAnalyzer.highlight(QualityImageFrame(width: 10, height: 1, luminance: atWarning, objectMask: [Bool](repeating: true, count: 10)), thresholds: thresholds)
        XCTAssertEqual(warning.band, .warn)
        XCTAssertTrue(warning.reasons.contains("highlight_clipping_warn"))
        let atReject = [Double](repeating: 1.0, count: 3) + [Double](repeating: 0.5, count: 7)
        XCTAssertEqual(LuminanceClippingAnalyzer.highlight(QualityImageFrame(width: 10, height: 1, luminance: atReject, objectMask: [Bool](repeating: true, count: 10)), thresholds: thresholds).band, .reject)
    }

    func testPL0096CandidateRuntimeUsesGlossyPETHighlightPolicyAndRawFraction() {
        let frame = QualityImageFrame(width: 10, height: 10, luminance: [Double](repeating: 1.0, count: 3) + [Double](repeating: 0.5, count: 97), objectMask: [Bool](repeating: true, count: 100))
        let glossy = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.glossyPET).evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "glossy", sequence: 1, monotonicTimestamp: 1, frame: frame))
        let matte = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE).evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "matte", sequence: 1, monotonicTimestamp: 1, frame: frame))
        XCTAssertEqual(glossy.quality.metrics.highlightClipping.clippedFraction, 0.03)
        XCTAssertEqual(glossy.quality.metrics.highlightClipping.band, .warn)
        XCTAssertEqual(matte.quality.metrics.highlightClipping.band, .pass)
        XCTAssertTrue(glossy.quality.warnings.contains("highlight_clipping_warn"))
    }

    func testPL0097ShadowClippingUsesObjectRegionAndExplainsMissingMask() {
        let objectMask = [Bool](repeating: true, count: 20) + [Bool](repeating: false, count: 80)
        let pixels = [Double](repeating: 0.01, count: 20) + [Double](repeating: 0.5, count: 80)
        let objectMetric = LuminanceClippingAnalyzer.shadow(QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: objectMask))
        XCTAssertEqual(objectMetric.band, .reject)
        XCTAssertEqual(objectMetric.objectClippedFraction, 1.0)
        let noMask = LuminanceClippingAnalyzer.shadow(QualityImageFrame(width: 10, height: 10, luminance: pixels))
        XCTAssertTrue(noMask.reasons.contains("shadow_object_region_unavailable"))
    }

    func testPL0097CandidateRuntimePublishesShadowBandsAndRawObjectFraction() {
        let mask = (0..<100).map { index in
            let x = index % 10; let y = index / 10
            return (1...8).contains(x) && (1...8).contains(y)
        }
        let normal = [Double](repeating: 0.5, count: 100)
        let objectIndices = mask.indices.filter { mask[$0] }
        func withClippedObjectPixels(_ count: Int) -> [Double] {
            var pixels = normal
            objectIndices.prefix(count).forEach { pixels[$0] = 0.01 }
            return pixels
        }
        let localized = withClippedObjectPixels(1)
        let warning = withClippedObjectPixels(8)
        let broad = withClippedObjectPixels(16)
        let runtime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        func evaluate(_ luminance: [Double], id: String) -> ClippingMetric {
            let frame = QualityImageFrame(width: 10, height: 10, luminance: luminance, objectMask: mask)
            return runtime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: id, sequence: 1, monotonicTimestamp: 1, frame: frame)).quality.metrics.shadowClipping
        }
        XCTAssertEqual(evaluate(normal, id: "normal").band, .pass)
        XCTAssertEqual(evaluate(localized, id: "localized").band, .pass)
        XCTAssertEqual(evaluate(warning, id: "warning").band, .warn)
        XCTAssertEqual(evaluate(warning, id: "warning").objectClippedFraction, 0.125)
        XCTAssertEqual(evaluate(broad, id: "broad").band, .reject)
        let noMask = runtime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "no-mask", sequence: 1, monotonicTimestamp: 1, frame: QualityImageFrame(width: 10, height: 10, luminance: normal))).quality.metrics.shadowClipping
        XCTAssertNil(noMask.objectClippedFraction)
        XCTAssertTrue(noMask.reasons.contains("shadow_object_region_unavailable"))
    }

    func testPL0098FramingDistinguishesSmallAcceptableAndCroppedObjects() {
        let pixels = [Double](repeating: 0.5, count: 100)
        let smallMask = (0..<100).map { $0 == 44 }
        XCTAssertEqual(FramingAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: smallMask)).band, .tooSmall)
        let goodMask = (0..<100).map { index in
            let x = index % 10; let y = index / 10
            return (2...7).contains(x) && (2...7).contains(y)
        }
        XCTAssertEqual(FramingAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: goodMask)).band, .acceptable)
        let edgeMask = (0..<100).map { index in index % 10 < 9 && index / 10 > 0 && index / 10 < 9 }
        XCTAssertEqual(FramingAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: edgeMask)).band, .cropped)
        XCTAssertEqual(FramingAnalyzer.analyze(.unavailable).band, .unavailable)
    }

    func testPL0098CandidateRuntimePublishesFramingStateAtSizeAndMarginBoundaries() {
        let pixels = [Double](repeating: 0.5, count: 100)
        let smallMask = (0..<100).map { $0 == 44 }
        let centeredMask = (0..<100).map { index in
            let x = index % 10; let y = index / 10
            return (2...7).contains(x) && (2...7).contains(y)
        }
        let edgeMask = (0..<100).map { index in index % 10 < 9 && index / 10 > 0 && index / 10 < 9 }
        let oversizedMask = (0..<100).map { index in index % 10 != 0 }
        let runtime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        func framing(_ mask: [Bool]?, id: String) -> FramingMetric {
            let frame = QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: mask)
            return runtime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: id, sequence: 1, monotonicTimestamp: 1, frame: frame)).quality.metrics.framing
        }
        XCTAssertEqual(framing(smallMask, id: "small").band, .tooSmall)
        XCTAssertEqual(framing(centeredMask, id: "centered").band, .acceptable)
        XCTAssertEqual(framing(edgeMask, id: "edge").band, .cropped)
        XCTAssertEqual(framing(oversizedMask, id: "oversized").band, .cropped)
        XCTAssertEqual(framing(nil, id: "unavailable").band, .unavailable)
        XCTAssertEqual(framing(centeredMask, id: "centered").objectFraction, 0.36)

        let exactSizePreset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(framing: FramingThresholds(minimumObjectFraction: 0.36, maximumObjectFraction: 0.82, minimumMargin: 0.19)), coverage: PackagingPresetCatalog.matteHDPE.coverage, lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let exactSize = M04CandidateQualityRuntime(preset: exactSizePreset).evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "exact-size", sequence: 1, monotonicTimestamp: 1, frame: QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: centeredMask))).quality.metrics.framing
        XCTAssertEqual(exactSize.band, .acceptable)
        let exactMarginPreset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(framing: FramingThresholds(minimumObjectFraction: 0.36, maximumObjectFraction: 0.82, minimumMargin: 0.2)), coverage: PackagingPresetCatalog.matteHDPE.coverage, lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let exactMargin = M04CandidateQualityRuntime(preset: exactMarginPreset).evaluate(M04CandidateFrameInput(sessionID: "s", captureID: "exact-margin", sequence: 1, monotonicTimestamp: 1, frame: QualityImageFrame(width: 10, height: 10, luminance: pixels, objectMask: centeredMask))).quality.metrics.framing
        XCTAssertEqual(exactMargin.band, .cropped)
    }

    func testPL0099BackgroundComplexityExcludesObjectAndWarnsOnClutter() {
        let cleanPixels = [Double](repeating: 0.5, count: 100)
        let mask = (0..<100).map { index in (3...6).contains(index % 10) && (3...6).contains(index / 10) }
        XCTAssertEqual(BackgroundComplexityAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: cleanPixels, objectMask: mask)).band, .clean)
        let clutter = (0..<100).map { index in mask[index] ? 0.5 : ((index % 2 == 0) ? 0.0 : 1.0) }
        let clutterMetric = BackgroundComplexityAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: clutter, objectMask: mask))
        XCTAssertEqual(clutterMetric.band, .warning)
        XCTAssertGreaterThan(clutterMetric.edgeDensity ?? 0, 0)
        XCTAssertEqual(BackgroundComplexityAnalyzer.analyze(QualityImageFrame(width: 10, height: 10, luminance: cleanPixels)).band, .unavailable)
    }

    func testPL0099CandidateRuntimePublishesBoundedBackgroundMetricAndFallback() {
        let mask = (0..<100).map { index in (3...6).contains(index % 10) && (3...6).contains(index / 10) }
        let cleanPixels = [Double](repeating: 0.5, count: 100)
        let moderatePixels = (0..<100).map { index in mask[index] ? 0.5 : ((index % 5 == 0) ? 0.4 : 0.5) }
        let clutterPixels = (0..<100).map { index in mask[index] ? 0.5 : ((index % 2 == 0) ? 0.0 : 1.0) }
        let runtime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        func background(_ luminance: [Double], mask: [Bool]?, id: String) -> BackgroundComplexityMetric {
            let frame = QualityImageFrame(width: 10, height: 10, luminance: luminance, objectMask: mask)
            return runtime.evaluate(M04CandidateFrameInput(sessionID: "s", captureID: id, sequence: 1, monotonicTimestamp: 1, frame: frame)).quality.metrics.background
        }
        XCTAssertEqual(background(cleanPixels, mask: mask, id: "clean").band, .clean)
        XCTAssertEqual(background(moderatePixels, mask: mask, id: "moderate").band, .clean)
        let clutter = background(clutterPixels, mask: mask, id: "clutter")
        XCTAssertEqual(clutter.band, .warning)
        XCTAssertGreaterThan(clutter.edgeDensity ?? 0, 0)
        let unavailable = background(cleanPixels, mask: nil, id: "unavailable")
        XCTAssertEqual(unavailable.band, .unavailable)
        XCTAssertTrue(unavailable.reasons.contains("background_object_region_unavailable"))
    }

    func testPL0100QualityDecisionHasStablePrecedenceAndRetainsWarnings() {
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let passClip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: NormalizedBounds(minX: 0.2, minY: 0.2, maxX: 0.8, maxY: 0.8), margins: ["left": 0.2], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0.3, luminanceVariance: 0.01, edgeDensity: 0.2, sampledPixelCount: 10, band: .warning, reasons: ["background_complexity_warning"])
        let warningDecision = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: passClip, shadowClipping: passClip, framing: frame, background: background))
        XCTAssertEqual(warningDecision.decision, .accept)
        XCTAssertTrue(warningDecision.warnings.contains("background_complexity_warning"))
        let rejected = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: passClip, shadowClipping: passClip, framing: FramingMetric(availability: .available, objectFraction: 0.01, bounds: nil, margins: [:], band: .tooSmall, reasons: ["framing_too_small"]), background: background))
        XCTAssertEqual(rejected.decision, .reject)
        XCTAssertEqual(rejected.reasons, ["framing_too_small"])
    }

    func testPL0100UnavailableClippingPolicyTableAndRuntimePrecedence() {
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let unavailableHighlight = ClippingMetric(availability: .unavailable, clippedFraction: nil, objectClippedFraction: nil, clippedPixelCount: 0, analyzedPixelCount: 0, band: .unavailable, reasons: ["highlight_clipping_unavailable"])
        let unavailableShadow = ClippingMetric(availability: .unavailable, clippedFraction: nil, objectClippedFraction: nil, clippedPixelCount: 0, analyzedPixelCount: 0, band: .unavailable, reasons: ["shadow_clipping_unavailable"])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let metrics = CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: unavailableHighlight, shadowClipping: unavailableShadow, framing: frame, background: background)
        let cases: [(QualityDecisionPolicy, CandidateQualityDecision, [String], [String])] = [
            (.provisional, .accept, [], ["highlight_clipping_unavailable", "shadow_clipping_unavailable"]),
            (QualityDecisionPolicy(rejectUnavailableClipping: true), .reject, ["highlight_clipping_unavailable", "shadow_clipping_unavailable"], [])
        ]
        for (policy, expectedDecision, expectedReasons, expectedWarnings) in cases {
            let decision = QualityDecisionEngine.evaluate(metrics, policy: policy)
            XCTAssertEqual(decision.decision, expectedDecision)
            XCTAssertEqual(decision.reasons, expectedReasons)
            XCTAssertEqual(decision.warnings, expectedWarnings)
        }
        let defaultRuntime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        let strictRuntime = M04CandidateQualityRuntime(preset: PackagingPresetCatalog.matteHDPE, decisionPolicy: QualityDecisionPolicy(rejectUnavailableClipping: true))
        let defaultQuality = defaultRuntime.evaluateQuality(frame: .unavailable, motion: nil)
        let strictQuality = strictRuntime.evaluateQuality(frame: .unavailable, motion: nil)
        XCTAssertTrue(defaultQuality.warnings.contains("highlight_clipping_unavailable"))
        XCTAssertTrue(strictQuality.reasons.contains("highlight_clipping_unavailable"))
    }

    func testPL0101QualityCandidateLogIsBoundedOrderedAndSanitized() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "session")
        let store = QualityCandidateLogStore(layout: layout, maximumRecords: 2)
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let decision = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: frame, background: background))
        for sequence in 0..<3 { try await store.append(QualityCandidateLog(sessionID: "C:/private/session", captureID: "capture/\(sequence)", sequence: sequence, monotonicTimestamp: Double(sequence), decision: decision)) }
        let entries = try await store.snapshot()
        XCTAssertEqual(entries.map(\.sequence), [1, 2])
        XCTAssertFalse(entries[0].sessionID.contains("/"))
        XCTAssertFalse(entries[0].captureID.contains("/"))
        XCTAssertTrue(FileManager.default.fileExists(atPath: layout.qualityLog.path))
    }

    @MainActor
    func testPL0101CandidateRuntimeLogsAcceptedAndRejectedEntriesAndReopens() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "runtime-session")
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        let acceptedFrame = QualityImageFrame(width: 10, height: 10, luminance: (0..<100).map { (($0 / 10 + $0 % 10) % 2 == 0) ? 0.2 : 0.8 }, objectMask: (0..<100).map { index in let x = index % 10; let y = index / 10; return (2...7).contains(x) && (2...7).contains(y) })
        let rejectedFrame = QualityImageFrame(width: 10, height: 10, luminance: [Double](repeating: 0.5, count: 100), objectMask: (0..<100).map { $0 == 44 })
        let accepted = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "runtime-session", captureID: "accepted", sequence: 0, monotonicTimestamp: 10, frame: acceptedFrame))
        let rejected = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "runtime-session", captureID: "rejected", sequence: 1, monotonicTimestamp: 11, frame: rejectedFrame))
        XCTAssertEqual(accepted.quality.decision, .accept)
        XCTAssertEqual(rejected.quality.decision, .reject)
        let reopened = try await QualityCandidateLogStore(layout: layout).snapshot()
        XCTAssertEqual(reopened.map(\.captureID), ["accepted", "rejected"])
        XCTAssertEqual(reopened.map(\.sequence), [0, 1])
        XCTAssertEqual(reopened.map(\.monotonicTimestamp), [10, 11])
    }

    func testPL0101CorruptQualityLogFailsClosedWithoutMutatingCanonicalSessionFiles() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "corrupt-runtime")
        let sessionStore = ScanSessionStore(layout: layout)
        try await sessionStore.create(NewScanDraft(sessionID: "corrupt-runtime", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let record = AcceptedCaptureRecord(captureID: "accepted", sequence: 0, sourceFilename: "accepted.heic", metadataFilename: "accepted.json")
        let recordData = try JSONEncoder().encode(record)
        let stateData = try Data(contentsOf: layout.state)
        try await sessionStore.storeAcceptedCapture(source: Data([1, 2, 3]), record: record, metadata: recordData, state: stateData)
        let canonicalPaths = [layout.metadata, layout.state, layout.images.appendingPathComponent("accepted.heic"), layout.photoRecords.appendingPathComponent("accepted.json")]
        let canonicalBefore = try canonicalPaths.map { try Data(contentsOf: $0) }

        try Data("{malformed quality jsonl".utf8).write(to: layout.qualityLog, options: .atomic)
        do {
            _ = try await QualityCandidateLogStore(layout: layout).snapshot()
            XCTFail("corrupt quality log must fail closed")
        } catch {
            XCTAssertEqual(error as? QualityLogStoreError, .corruptLog)
        }
        XCTAssertEqual(try canonicalPaths.map { try Data(contentsOf: $0) }, canonicalBefore)
    }

    func testPL0102CoverageMapsWrapAroundAndRejectsUnavailablePose() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 4, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        var model = OrbitCoverageModel(configuration: configuration)
        let zero = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let wrap = PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: -0.01, y: 0, z: -1).values, tracking: .normal)
        XCTAssertEqual(model.observe(captureID: "zero", poseBinding: acceptedPoseBinding(captureID: "zero", pose: zero)).sector?.azimuthIndex, 0)
        XCTAssertEqual(model.observe(captureID: "wrap", poseBinding: acceptedPoseBinding(captureID: "wrap", pose: wrap)).sector?.azimuthIndex, 3)
        XCTAssertEqual(model.observe(captureID: "duplicate", poseBinding: acceptedPoseBinding(captureID: "duplicate", pose: zero)).status, "available")
        XCTAssertEqual(model.observe(captureID: "missing", poseBinding: nil).status, "pose_unavailable")
        XCTAssertEqual(model.snapshot().duplicateCaptureIDs, ["duplicate"])
        XCTAssertEqual(model.snapshot().invalidCaptureIDs, ["missing"])
        XCTAssertFalse(model.snapshot().isComplete)
    }

    @MainActor
    func testPL0102CoverageAcceptsOnlyAuthoritativeAlignedBindingAndUpdatesActiveRuntime() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 4, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        var model = OrbitCoverageModel(configuration: configuration)
        let availablePose = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let stale = PoseCaptureBinding(captureID: "stale", captureTimestamp: 1, aligned: AlignedPose(sample: nil, delta: 1, status: "stale"))
        let invalid = PoseCaptureBinding(captureID: "invalid", captureTimestamp: 1, aligned: AlignedPose(sample: nil, delta: 0, status: "invalid_transform"))
        XCTAssertEqual(model.observe(captureID: "stale", poseBinding: stale).status, "pose_stale")
        XCTAssertEqual(model.observe(captureID: "invalid", poseBinding: invalid).status, "pose_invalid_transform")
        XCTAssertEqual(model.observe(captureID: "mismatch", poseBinding: acceptedPoseBinding(captureID: "other", pose: availablePose)).status, "pose_capture_mismatch")
        XCTAssertEqual(model.snapshot().capturedSectors.count, 0)

        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        vm.configureM04QualityRuntime(preset: preset)
        let record = AcceptedCaptureRecord(captureID: "accepted", sequence: 0, sourceFilename: "accepted.heic", metadataFilename: "accepted.json", poseBinding: acceptedPoseBinding(captureID: "accepted", pose: availablePose))
        XCTAssertEqual(vm.recordAcceptedCaptureCoverage(record).status, "available")
        XCTAssertEqual(vm.m04Coverage.capturedSectors.count, 1)
        XCTAssertEqual(vm.m04Coverage.invalidCaptureIDs, [])
    }

    func testPL0102CoverageUsesExactElevationBoundariesAndAdjacentValuesDeterministically() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 4, rings: [
            CoverageRingDefinition(id: "lower", minimumElevation: -30, maximumElevation: -5),
            CoverageRingDefinition(id: "middle", minimumElevation: -5, maximumElevation: 5),
            CoverageRingDefinition(id: "upper", minimumElevation: 5, maximumElevation: 30)
        ])
        func binding(_ captureID: String, elevation: Double) -> PoseCaptureBinding? {
            let radians = elevation * Double.pi / 180
            let pose = PoseSample(timestamp: Double(captureID.count), transform: CoordinateTransform.translation(x: 0, y: tan(radians), z: -1).values, tracking: .normal)
            return acceptedPoseBinding(captureID: captureID, pose: pose)
        }
        var model = OrbitCoverageModel(configuration: configuration)
        XCTAssertEqual(model.observe(captureID: "lower-min", poseBinding: binding("lower-min", elevation: -30)).sector?.ringID, "lower")
        XCTAssertNil(model.observe(captureID: "below-lower-min", poseBinding: binding("below-lower-min", elevation: -30.0001)).sector)
        XCTAssertEqual(model.observe(captureID: "lower-max", poseBinding: binding("lower-max", elevation: -5)).sector?.ringID, "middle")
        XCTAssertEqual(model.observe(captureID: "middle-min", poseBinding: binding("middle-min", elevation: -5)).sector?.ringID, "middle")
        XCTAssertEqual(model.observe(captureID: "middle-max", poseBinding: binding("middle-max", elevation: 5)).sector?.ringID, "upper")
        XCTAssertEqual(model.observe(captureID: "upper-min", poseBinding: binding("upper-min", elevation: 5)).sector?.ringID, "upper")
        XCTAssertEqual(model.observe(captureID: "upper-inside", poseBinding: binding("upper-inside", elevation: 5.0001)).sector?.ringID, "upper")
        XCTAssertNil(model.observe(captureID: "above-upper-max", poseBinding: binding("above-upper-max", elevation: 30)).sector)

        let snapshot = model.snapshot()
        XCTAssertEqual(snapshot.capturedSectors.map(\.id), ["lower-a0", "middle-a0", "upper-a0"])
        XCTAssertEqual(snapshot.invalidCaptureIDs, ["below-lower-min", "above-upper-max"])
        XCTAssertEqual(snapshot.missingSectors.count, 9)
    }

    func testPL0103CoverageViewModelLabelsEmptyPartialCompleteAndUnavailableStates() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        let emptyModel = CoverageViewModel(snapshot: OrbitCoverageModel(configuration: configuration).snapshot())
        XCTAssertTrue(emptyModel.statusText.contains("missing"))
        var unavailable = OrbitCoverageModel(configuration: configuration)
        _ = unavailable.observe(captureID: "unavailable", poseBinding: nil)
        XCTAssertEqual(CoverageViewModel(snapshot: unavailable.snapshot()).statusText, "Coverage evidence unavailable")
        var partial = OrbitCoverageModel(configuration: configuration)
        _ = partial.observe(captureID: "one", poseBinding: acceptedPoseBinding(captureID: "one", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)))
        let partialModel = CoverageViewModel(snapshot: partial.snapshot(), targeted: CoverageSector(ringID: "middle", azimuthIndex: 1))
        XCTAssertTrue(partialModel.items.contains { $0.status == .targeted })
        var complete = OrbitCoverageModel(configuration: configuration)
        _ = complete.observe(captureID: "one", poseBinding: acceptedPoseBinding(captureID: "one", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)))
        _ = complete.observe(captureID: "two", poseBinding: acceptedPoseBinding(captureID: "two", pose: PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: -1, y: 0, z: 0).values, tracking: .normal)))
        XCTAssertEqual(CoverageViewModel(snapshot: complete.snapshot()).statusText, "Coverage complete")
    }

    @MainActor
    func testPL0103ActiveRuntimeCoverageTargetAdvancesAfterAcceptedEvidence() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset)
        XCTAssertTrue(vm.m04CoverageActive)
        XCTAssertEqual(vm.m04CoverageTarget, CoverageSector(ringID: "middle", azimuthIndex: 0))
        let pose = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "accepted", sequence: 0, sourceFilename: "a.heic", metadataFilename: "a.json", poseBinding: acceptedPoseBinding(captureID: "accepted", pose: pose)))
        XCTAssertEqual(vm.m04CoverageTarget, CoverageSector(ringID: "middle", azimuthIndex: 1))
        XCTAssertTrue(CoverageViewModel(snapshot: vm.m04Coverage, targeted: vm.m04CoverageTarget).accessibilityText.contains("middle sector 2 targeted"))
    }

    func testPL0104AutoCaptureRequiresAllGatesAndRearmsAfterCooldown() {
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: frame, background: background))
        let admission = CaptureAdmissionController()
        let target = CoverageSector(ringID: "middle", azimuthIndex: 0)
        let input = AutoCaptureInput(monotonicTimestamp: 10, poseEligible: true, targetSector: target, quality: quality, overlapAllowed: true, admission: admission)
        var controller = AutoCaptureController(cooldownSeconds: 1)
        XCTAssertTrue(controller.begin(input).allowed)
        XCTAssertFalse(controller.begin(input).allowed)
        controller.complete(success: true, monotonicTimestamp: 10)
        XCTAssertFalse(controller.evaluate(input).allowed)
        XCTAssertTrue(controller.evaluate(AutoCaptureInput(monotonicTimestamp: 11.1, poseEligible: true, targetSector: target, quality: quality, overlapAllowed: true, admission: admission)).allowed)
        XCTAssertTrue(controller.evaluate(AutoCaptureInput(monotonicTimestamp: 11.1, poseEligible: false, targetSector: target, quality: quality, overlapAllowed: true, admission: admission)).reasons.contains("pose_ineligible"))
    }

    func testPL0104ProductionGateMatrixNeverInvokesBackendWhenBlocked() async {
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let metrics = CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: frame, background: background)
        let acceptedQuality = QualityDecisionEngine.evaluate(metrics)
        let rejectedQuality = QualityDecision(decision: .reject, reasons: ["sharpness_reject"], warnings: [], metrics: metrics)
        let target = CoverageSector(ringID: "middle", azimuthIndex: 0)
        let ready = CaptureAdmissionController()
        let backend = CountingStillPhotoBackend()
        let gated = AdmissionControlledStillCaptureService(backend: backend)
        await gated.updateAdmission(ready)
        let guided = GuidedAutoCaptureService(stillCapture: gated, cooldownSeconds: 0.75)
        func input(_ timestamp: TimeInterval, poseEligible: Bool, targetSector: CoverageSector?, quality: QualityDecision, overlapAllowed: Bool, admission: CaptureAdmissionController) -> AutoCaptureInput {
            AutoCaptureInput(monotonicTimestamp: timestamp, poseEligible: poseEligible, targetSector: targetSector, quality: quality, overlapAllowed: overlapAllowed, duplicateDecision: DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate"), admission: admission)
        }

        let qualityBlocked = await guided.request(captureID: "quality-blocked", input: input(1, poseEligible: true, targetSector: target, quality: rejectedQuality, overlapAllowed: true, admission: ready))
        XCTAssertFalse(qualityBlocked.decision.allowed)
        XCTAssertTrue(qualityBlocked.decision.reasons.contains("sharpness_reject"))
        let targetBlocked = await guided.request(captureID: "target-blocked", input: input(2, poseEligible: true, targetSector: nil, quality: acceptedQuality, overlapAllowed: false, admission: ready))
        XCTAssertFalse(targetBlocked.decision.allowed)
        XCTAssertTrue(targetBlocked.decision.reasons.contains("coverage_target_missing"))
        let poseBlocked = await guided.request(captureID: "pose-blocked", input: input(3, poseEligible: false, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: ready))
        XCTAssertFalse(poseBlocked.decision.allowed)
        XCTAssertTrue(poseBlocked.decision.reasons.contains("pose_ineligible"))
        let overlapBlocked = await guided.request(captureID: "overlap-blocked", input: input(4, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: false, admission: ready))
        XCTAssertFalse(overlapBlocked.decision.allowed)
        XCTAssertTrue(overlapBlocked.decision.reasons.contains("overlap_not_allowed"))
        var hardStop = CaptureAdmissionController()
        hardStop.update(.hardStop(HealthDecision(severity: .hardStop, messages: ["test health hard stop"])))
        let healthBlocked = await guided.request(captureID: "health-blocked", input: input(5, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: hardStop))
        XCTAssertFalse(healthBlocked.decision.allowed)
        XCTAssertTrue(healthBlocked.decision.reasons.contains("test health hard stop"))
        let blockedCount = await backend.requestCount
        XCTAssertEqual(blockedCount, 0)

        var controller = AutoCaptureController(cooldownSeconds: 1)
        let controllerInput = input(10, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: ready)
        XCTAssertTrue(controller.begin(controllerInput).allowed)
        XCTAssertFalse(controller.begin(controllerInput).allowed)
        controller.complete(success: false, monotonicTimestamp: 10)
        XCTAssertTrue(controller.evaluate(controllerInput).allowed)

        let accepted = await guided.request(captureID: "accepted", input: input(20, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: ready))
        XCTAssertTrue(accepted.decision.allowed)
        XCTAssertNotNil(accepted.result)
        let acceptedCount = await backend.requestCount
        XCTAssertEqual(acceptedCount, 1)
        let cooldownBlocked = await guided.request(captureID: "cooldown-blocked", input: input(20.74, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: ready))
        XCTAssertFalse(cooldownBlocked.decision.allowed)
        XCTAssertTrue(cooldownBlocked.decision.reasons.contains("auto_capture_cooldown"))
        let cooldownCount = await backend.requestCount
        XCTAssertEqual(cooldownCount, 1)
        let cooldownBoundary = await guided.request(captureID: "cooldown-boundary", input: input(20.75, poseEligible: true, targetSector: target, quality: acceptedQuality, overlapAllowed: true, admission: ready))
        XCTAssertTrue(cooldownBoundary.decision.allowed)
        let boundaryCount = await backend.requestCount
        XCTAssertEqual(boundaryCount, 2)
    }

    @MainActor
    func testPL0104ProductionAutoCaptureUsesHealthGatedBackendAndAcceptedTransaction() async throws {
        struct Backend: TimestampedStillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([1, 2, 3]), CaptureDimensions(width: 2, height: 1)) }
            func lastCaptureMonotonicTimestamp() async -> TimeInterval? { 10 }
        }
        let vm = CaptureRuntimeViewModel(trackingService: SequenceTrackingService([TrackingQualityClassifier.classify(state: .normal)]), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "auto")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "auto", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        await vm.bindStillCaptureBackend(Backend())
        await vm.start(); await vm.refresh(); await vm.refresh()
        let frame = QualityImageFrame(width: 64, height: 64, luminance: (0..<4096).map { (($0 / 64 + $0 % 64) % 2 == 0) ? 0.2 : 0.8 }, objectMask: (0..<4096).map { index in let x = index % 64; let y = index / 64; return (16...47).contains(x) && (16...47).contains(y) })
        _ = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "auto", captureID: "candidate", sequence: 0, monotonicTimestamp: 10, frame: frame))
        var poses = PoseBuffer(); poses.append(PoseSample(timestamp: 10, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal))
        let record = AcceptedCaptureRecord(captureID: "auto-capture", sequence: 0, sourceFilename: "auto-capture.heic", metadataFilename: "auto-capture.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "auto", nextSequence: 1, epoch: 0, acceptedIDs: ["auto-capture"]))
        let metadata = try JSONEncoder().encode(record)
        let outcome = try await vm.requestAutoCaptureAndPersist(captureID: "auto-capture", monotonicTimestamp: 10, record: record, metadata: metadata, state: state, store: store, poses: poses, motion: MotionBuffer())
        XCTAssertTrue(outcome.decision.allowed)
        XCTAssertNotNil(outcome.still)
        XCTAssertEqual(vm.m04Coverage.capturedSectors.count, 1)
        let cooldown = await vm.requestAutoCapture(captureID: "cooldown", monotonicTimestamp: 10.1)
        XCTAssertTrue(cooldown.decision.reasons.contains("auto_capture_cooldown"))
        await vm.stop()
    }

    func testPL0105NearDuplicateDetectionPreservesUsefulParallaxAndFailsSafeWithoutPose() {
        // Duplicate rules are tested on the previous single middle ring (elevation 0 in range).
        let legacy = OrbitCoverageConfiguration(azimuthBinCount: 8, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 15)])
        let base = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let accepted = DuplicateEvidence(captureID: "accepted", pose: base, visualSignature: [1, 2, 3])
        let duplicate = NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "candidate", pose: base, visualSignature: [1, 2, 3]), accepted: [accepted], configuration: legacy)
        XCTAssertTrue(duplicate.isDuplicate)
        let parallax = PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: 0.2, y: 0, z: -1).values, tracking: .normal)
        XCTAssertFalse(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "parallax", pose: parallax), accepted: [accepted], configuration: legacy).isDuplicate)
        let stale = PoseSample(timestamp: 3, transform: base.transform, tracking: .limited)
        XCTAssertEqual(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "stale", pose: stale), accepted: [accepted], configuration: legacy).reasonCode, "duplicate_pose_unavailable")
    }

    func testPL0105AcceptedPoseBindingDuplicateDecisionFeedsAutoGate() {
        // Duplicate rules are tested on the previous single middle ring (elevation 0 in range).
        let legacy = OrbitCoverageConfiguration(azimuthBinCount: 8, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 15)])
        let base = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let binding = acceptedPoseBinding(captureID: "accepted", pose: base)
        let duplicate = NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "candidate", poseBinding: acceptedPoseBinding(captureID: "candidate", pose: base), visualSignature: [1, 2, 3]), accepted: [DuplicateEvidence(captureID: "accepted", poseBinding: binding, visualSignature: [1, 2, 3])], configuration: legacy)
        XCTAssertTrue(duplicate.isDuplicate)
        XCTAssertEqual(duplicate.reasonCode, "near_duplicate_candidate")
        let stale = PoseCaptureBinding(captureID: "candidate", captureTimestamp: 1, aligned: AlignedPose(sample: nil, delta: 1, status: "stale"))
        let useful = NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "candidate", poseBinding: stale), accepted: [DuplicateEvidence(captureID: "accepted", poseBinding: binding)], configuration: legacy)
        XCTAssertFalse(useful.isDuplicate)
        XCTAssertEqual(useful.reasonCode, "duplicate_pose_unavailable")
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: frame, background: background))
        let input = AutoCaptureInput(monotonicTimestamp: 1, poseEligible: true, targetSector: CoverageSector(ringID: "middle", azimuthIndex: 0), quality: quality, overlapAllowed: true, duplicateDecision: duplicate, admission: CaptureAdmissionController())
        XCTAssertTrue(AutoCaptureController().evaluate(input).reasons.contains("near_duplicate_candidate"))
        // Strict order: auto-capture off the next wedge is refused.
        let outOfOrder = AutoCaptureInput(monotonicTimestamp: 1, poseEligible: true, targetSector: CoverageSector(ringID: "middle", azimuthIndex: 0), quality: quality, overlapAllowed: true, admission: CaptureAdmissionController(), inOrder: false)
        XCTAssertTrue(AutoCaptureController().evaluate(outOfOrder).reasons.contains("capture_out_of_order"))
    }

    func testPL0105DuplicateDetectorProvesTranslationElevationAndSignatureBoundaries() {
        // Duplicate rules are tested on the previous single middle ring (elevation 0 in range).
        let legacy = OrbitCoverageConfiguration(azimuthBinCount: 8, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 15)])
        let basePose = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let accepted = DuplicateEvidence(captureID: "accepted", pose: basePose, visualSignature: [0, 0, 0, 0])

        let translationPolicy = DuplicatePolicy(maximumTranslationMeters: 0.04, maximumElevationDifference: 0, maximumSignatureDistance: 0)
        let atTranslation = PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: 0.04, y: 0, z: -1).values, tracking: .normal)
        let pastTranslation = PoseSample(timestamp: 3, transform: CoordinateTransform.translation(x: 0.040001, y: 0, z: -1).values, tracking: .normal)
        XCTAssertTrue(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "translation-at", pose: atTranslation), accepted: [accepted], configuration: legacy, policy: translationPolicy).isDuplicate)
        XCTAssertFalse(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "translation-past", pose: pastTranslation), accepted: [accepted], configuration: legacy, policy: translationPolicy).isDuplicate)

        let elevationPolicy = DuplicatePolicy(maximumTranslationMeters: 1, maximumElevationDifference: 4, maximumSignatureDistance: 0)
        let atElevation = PoseSample(timestamp: 4, transform: CoordinateTransform.translation(x: 0, y: tan(4 * Double.pi / 180), z: -1).values, tracking: .normal)
        let pastElevation = PoseSample(timestamp: 5, transform: CoordinateTransform.translation(x: 0, y: tan(4.0001 * Double.pi / 180), z: -1).values, tracking: .normal)
        XCTAssertTrue(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "elevation-at", pose: atElevation), accepted: [accepted], configuration: legacy, policy: elevationPolicy).isDuplicate)
        XCTAssertFalse(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "elevation-past", pose: pastElevation), accepted: [accepted], configuration: legacy, policy: elevationPolicy).isDuplicate)

        let sameAzimuthUseful = PoseSample(timestamp: 6, transform: CoordinateTransform.translation(x: 0, y: tan(5 * Double.pi / 180), z: -1).values, tracking: .normal)
        XCTAssertFalse(NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "elevation-useful", pose: sameAzimuthUseful), accepted: [accepted], configuration: legacy, policy: translationPolicy).isDuplicate)

        let signaturePolicy = DuplicatePolicy(maximumTranslationMeters: 0, maximumElevationDifference: 0, maximumSignatureDistance: 2)
        let signaturePose = PoseSample(timestamp: 6, transform: CoordinateTransform.translation(x: 0.001, y: 0, z: -1).values, tracking: .normal)
        let signatureAt = DuplicateEvidence(captureID: "signature-at", pose: signaturePose, visualSignature: [0, 0, 1, 1])
        let signaturePast = DuplicateEvidence(captureID: "signature-past", pose: signaturePose, visualSignature: [0, 1, 1, 1])
        XCTAssertTrue(NearDuplicateDetector.evaluate(candidate: signatureAt, accepted: [accepted], configuration: legacy, policy: signaturePolicy).isDuplicate)
        XCTAssertFalse(NearDuplicateDetector.evaluate(candidate: signaturePast, accepted: [accepted], configuration: legacy, policy: signaturePolicy).isDuplicate)
    }

    func testPL0106StandardBottleCompletionRequiresEveryConfiguredRing() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "lower", minimumElevation: -30, maximumElevation: -5), CoverageRingDefinition(id: "middle", minimumElevation: -5, maximumElevation: 5), CoverageRingDefinition(id: "upper", minimumElevation: 5, maximumElevation: 30)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "lower", minimumSectorCount: 1), RingCoverageRequirement(ringID: "middle", minimumSectorCount: 1), RingCoverageRequirement(ringID: "upper", minimumSectorCount: 1)])
        var model = OrbitCoverageModel(configuration: configuration)
        _ = model.observe(captureID: "lower", poseBinding: acceptedPoseBinding(captureID: "lower", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: -0.2, z: -1).values, tracking: .normal)))
        _ = model.observe(captureID: "middle", poseBinding: acceptedPoseBinding(captureID: "middle", pose: PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)))
        XCTAssertFalse(RingCoverageEvaluation(snapshot: model.snapshot(), policy: policy).isComplete)
        XCTAssertEqual(RingCoverageEvaluation(snapshot: model.snapshot(), policy: policy).missingRingIDs, ["upper"])
        _ = model.observe(captureID: "upper", poseBinding: acceptedPoseBinding(captureID: "upper", pose: PoseSample(timestamp: 3, transform: CoordinateTransform.translation(x: 0, y: 0.2, z: -1).values, tracking: .normal)))
        XCTAssertTrue(RingCoverageEvaluation(snapshot: model.snapshot(), policy: policy).isComplete)
    }

    @MainActor
    func testPL0106ActivePresetRingPolicyPublishesUnevenGuidance() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "lower", minimumElevation: -30, maximumElevation: -5), CoverageRingDefinition(id: "middle", minimumElevation: -5, maximumElevation: 5), CoverageRingDefinition(id: "upper", minimumElevation: 5, maximumElevation: 30)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "lower", minimumSectorCount: 1), RingCoverageRequirement(ringID: "middle", minimumSectorCount: 1), RingCoverageRequirement(ringID: "upper", minimumSectorCount: 1)])
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset)
        XCTAssertEqual(vm.m04RingCoverage.missingRingIDs, ["lower", "middle", "upper"])
        let lower = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: -0.2, z: -1).values, tracking: .normal)
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "lower", sequence: 0, sourceFilename: "l.heic", metadataFilename: "l.json", poseBinding: acceptedPoseBinding(captureID: "lower", pose: lower)))
        XCTAssertEqual(vm.m04RingCoverage.missingRingIDs, ["middle", "upper"])
        XCTAssertTrue(vm.m04RingCoverage.guidance.contains("Capture more middle ring sectors"))
        XCTAssertFalse(vm.m04RingCoverage.isComplete)
    }

    @MainActor
    func testPL0106RingAndSectorBoundariesAreDeterministicInLiveGuidance() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 4, rings: [
            CoverageRingDefinition(id: "lower", minimumElevation: -30, maximumElevation: -5),
            CoverageRingDefinition(id: "middle", minimumElevation: -5, maximumElevation: 5),
            CoverageRingDefinition(id: "upper", minimumElevation: 5, maximumElevation: 30)
        ])
        let policy = StandardBottleCoveragePolicy(requirements: [
            RingCoverageRequirement(ringID: "lower", minimumSectorCount: 1),
            RingCoverageRequirement(ringID: "middle", minimumSectorCount: 1),
            RingCoverageRequirement(ringID: "upper", minimumSectorCount: 1)
        ])
        func binding(_ captureID: String, elevation: Double, azimuth: Double = 0) -> PoseCaptureBinding? {
            let elevationRadians = elevation * Double.pi / 180
            let azimuthRadians = azimuth * Double.pi / 180
            let pose = PoseSample(timestamp: Double(captureID.count), transform: CoordinateTransform.translation(x: sin(azimuthRadians), y: tan(elevationRadians), z: -cos(azimuthRadians)).values, tracking: .normal)
            return acceptedPoseBinding(captureID: captureID, pose: pose)
        }
        var model = OrbitCoverageModel(configuration: configuration)
        XCTAssertEqual(model.observe(captureID: "lower", poseBinding: binding("lower", elevation: -30)).sector, CoverageSector(ringID: "lower", azimuthIndex: 0))
        XCTAssertEqual(model.observe(captureID: "middle", poseBinding: binding("middle", elevation: -5)).sector, CoverageSector(ringID: "middle", azimuthIndex: 0))
        XCTAssertEqual(model.observe(captureID: "upper", poseBinding: binding("upper", elevation: 5)).sector, CoverageSector(ringID: "upper", azimuthIndex: 0))
        XCTAssertNil(model.observe(captureID: "outside", poseBinding: binding("outside", elevation: 30)).sector)
        XCTAssertEqual(model.observe(captureID: "azimuth-before", poseBinding: binding("azimuth-before", elevation: 0, azimuth: 89.999)).sector?.azimuthIndex, 0)
        XCTAssertEqual(model.observe(captureID: "azimuth-at", poseBinding: binding("azimuth-at", elevation: 0, azimuth: 90)).sector?.azimuthIndex, 1)
        XCTAssertEqual(model.observe(captureID: "azimuth-next", poseBinding: binding("azimuth-next", elevation: 0, azimuth: 180)).sector?.azimuthIndex, 2)
        XCTAssertEqual(model.observe(captureID: "azimuth-last", poseBinding: binding("azimuth-last", elevation: 0, azimuth: 359.999)).sector?.azimuthIndex, 3)

        let preset = PackagingPreset(id: .matteHDPE, version: "boundary-test", displayName: "Boundary Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset)
        XCTAssertEqual(vm.m04RingCoverage.missingRingIDs, ["lower", "middle", "upper"])
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "live-lower", sequence: 0, sourceFilename: "l.heic", metadataFilename: "l.json", poseBinding: binding("live-lower", elevation: -30)))
        XCTAssertEqual(vm.m04RingCoverage.missingRingIDs, ["middle", "upper"])
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "live-middle", sequence: 1, sourceFilename: "m.heic", metadataFilename: "m.json", poseBinding: binding("live-middle", elevation: -5)))
        XCTAssertEqual(vm.m04RingCoverage.missingRingIDs, ["upper"])
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "live-upper", sequence: 2, sourceFilename: "u.heic", metadataFilename: "u.json", poseBinding: binding("live-upper", elevation: 5)))
        XCTAssertTrue(vm.m04RingCoverage.isComplete)
        XCTAssertTrue(vm.m04RingCoverage.guidance.isEmpty)
    }

    func testPL0107DetailPassRequiresCoverageQualityAndExplicitMetadata() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "neck", minimumElevation: 15, maximumElevation: 45)])
        let policy = DetailPassPolicy(passID: .neck, minimumFramingFraction: 0.2, minimumSectorCount: 1)
        var model = OrbitCoverageModel(configuration: configuration)
        _ = model.observe(captureID: "neck", poseBinding: acceptedPoseBinding(captureID: "neck", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0.4, z: -1).values, tracking: .normal)))
        let framing = FramingMetric(availability: .available, objectFraction: 0.25, bounds: nil, margins: ["left": 0.2], band: .acceptable, reasons: [])
        let evaluation = DetailPassEvaluation(snapshot: model.snapshot(), framing: framing, policy: policy)
        XCTAssertTrue(evaluation.isComplete)
        XCTAssertEqual(evaluation.metadata.passID, .neck)
        let unavailable = DetailPassEvaluation(snapshot: OrbitCoverageSnapshot(configuration: configuration, capturedSectors: [], missingSectors: [CoverageSector(ringID: "neck", azimuthIndex: 0)], duplicateCaptureIDs: [], invalidCaptureIDs: ["missing"], observations: []), framing: framing, policy: policy)
        XCTAssertEqual(unavailable.metadata.evidenceStatus, "pose_evidence_unavailable")
    }

    @MainActor
    func testPL0107DetailPassRuntimeGatesAndPersistsPassMetadata() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([7, 8, 9]), CaptureDimensions(width: 2, height: 1)) }
        }
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let framing = FramingMetric(availability: .available, objectFraction: 0.25, bounds: nil, margins: ["left": 0.2], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: framing, background: background))
        let pose = PoseSample(timestamp: 10, transform: CoordinateTransform.translation(x: 0, y: 0.3, z: -1).values, tracking: .normal)
        let binding = acceptedPoseBinding(captureID: "detail", pose: pose)
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
        let accepted = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framing, poseBinding: binding, duplicateDecision: useful)
        XCTAssertTrue(accepted.allowed)
        XCTAssertEqual(accepted.metadata.passID, .neck)
        let rejected = vm.evaluateDetailPass(passID: .neck, quality: QualityDecision(decision: .reject, reasons: ["sharpness_reject"], warnings: [], metrics: quality.metrics), framing: framing, poseBinding: binding, duplicateDecision: useful)
        XCTAssertFalse(rejected.allowed)
        XCTAssertTrue(rejected.reasons.contains("sharpness_reject"))
        let duplicate = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framing, poseBinding: binding, duplicateDecision: DuplicateDecision(isDuplicate: true, reasonCode: "near_duplicate_candidate", matchedCaptureID: "old"))
        XCTAssertFalse(duplicate.allowed)
        let unavailable = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framing, poseBinding: nil, duplicateDecision: useful)
        XCTAssertTrue(unavailable.reasons.contains("pose_evidence_unavailable"))

        await vm.bindStillCaptureBackend(Backend())
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "detail")
        let store = ScanSessionStore(layout: layout); try await store.create(NewScanDraft(sessionID: "detail", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let record = AcceptedCaptureRecord(captureID: "detail", sequence: 0, sourceFilename: "detail.heic", metadataFilename: "detail.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "detail", nextSequence: 1, epoch: 0, acceptedIDs: ["detail"]))
        let outcome = try await vm.captureAndPersistDetailPass(passID: .neck, quality: quality, framing: framing, poseBinding: binding, duplicateDecision: useful, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertNotNil(outcome.still)
        let persisted = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("detail.json")))
        XCTAssertEqual(persisted.passMetadata?.passID, .neck)
        XCTAssertEqual(persisted.passMetadata?.evidenceStatus, "accepted")
    }

    @MainActor
    func testPL0107DetailPassFramingMinimumAndPersistenceBoundaries() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([6, 5, 4]), CaptureDimensions(width: 2, height: 1)) }
        }
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let framingAt = FramingMetric(availability: .available, objectFraction: 0.20, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let framingBelow = FramingMetric(availability: .available, objectFraction: 0.1999, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let framingAbove = FramingMetric(availability: .available, objectFraction: 0.2001, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: framingAt, background: background))
        let pose = acceptedPoseBinding(captureID: "boundary-detail", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0.3, z: -1).values, tracking: .normal))
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")

        let at = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framingAt, poseBinding: pose, duplicateDecision: useful)
        XCTAssertTrue(at.allowed)
        XCTAssertEqual(at.metadata.evidenceStatus, "accepted")
        let below = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framingBelow, poseBinding: pose, duplicateDecision: useful)
        XCTAssertFalse(below.allowed)
        XCTAssertEqual(below.metadata.evidenceStatus, "rejected")
        XCTAssertTrue(vm.m04DetailGuidance.contains("detail_framing_unacceptable"))
        let above = vm.evaluateDetailPass(passID: .neck, quality: quality, framing: framingAbove, poseBinding: pose, duplicateDecision: useful)
        XCTAssertTrue(above.allowed)

        await vm.bindStillCaptureBackend(Backend())
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "boundary-detail")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "boundary-detail", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let record = AcceptedCaptureRecord(captureID: "boundary-detail", sequence: 0, sourceFilename: "boundary-detail.heic", metadataFilename: "boundary-detail.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "boundary-detail", nextSequence: 1, epoch: 0, acceptedIDs: ["boundary-detail"]))
        let persisted = try await vm.captureAndPersistDetailPass(passID: .neck, quality: quality, framing: framingAt, poseBinding: pose, duplicateDecision: useful, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertNotNil(persisted.still)
        let persistedRecord = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("boundary-detail.json")))
        XCTAssertEqual(persistedRecord.passMetadata?.evidenceStatus, "accepted")
    }

    @MainActor
    func testPL0108BasePassHonorsSafetyStateAndPersistsAcceptedStatus() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([4, 5, 6]), CaptureDimensions(width: 2, height: 1)) }
        }
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "base", minimumElevation: -90, maximumElevation: 90)])
        var model = OrbitCoverageModel(configuration: configuration)
        let first = PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal)
        let second = PoseSample(timestamp: 2, transform: CoordinateTransform.translation(x: -1, y: 0, z: 0).values, tracking: .normal)
        _ = model.observe(captureID: "one", poseBinding: acceptedPoseBinding(captureID: "one", pose: first))
        _ = model.observe(captureID: "two", poseBinding: acceptedPoseBinding(captureID: "two", pose: second))
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept"), motionBlur: MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: []), highlightClipping: ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: []), shadowClipping: ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: []), framing: FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: []), background: BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])))
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
        let complete = BasePassEvaluation(snapshot: model.snapshot(), availability: BasePassAvailability(physicallyFeasible: true, reasonCode: "operator_confirmed_feasible"))
        XCTAssertEqual(complete.status, "complete")
        let incomplete = BasePassEvaluation(snapshot: OrbitCoverageModel(configuration: configuration).snapshot(), availability: BasePassAvailability(physicallyFeasible: true, reasonCode: "operator_confirmed_feasible"))
        XCTAssertEqual(incomplete.status, "incomplete")
        let unavailable = BasePassAcceptanceDecision(snapshot: model.snapshot(), availability: BasePassAvailability(physicallyFeasible: false, reasonCode: "object_cannot_be_safely_tilted"), quality: quality, poseBinding: acceptedPoseBinding(captureID: "base", pose: first), duplicateDecision: useful)
        XCTAssertFalse(unavailable.allowed)
        XCTAssertTrue(unavailable.reasons.contains("object_cannot_be_safely_tilted"))
        let rejectedPose = BasePassAcceptanceDecision(snapshot: model.snapshot(), availability: BasePassAvailability(physicallyFeasible: true, reasonCode: "operator_confirmed_feasible"), quality: quality, poseBinding: nil, duplicateDecision: useful)
        XCTAssertTrue(rejectedPose.reasons.contains("pose_evidence_unavailable"))

        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "base")
        let store = ScanSessionStore(layout: layout); try await store.create(NewScanDraft(sessionID: "base", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit)); try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        vm.configureM04QualityRuntime(preset: preset, layout: layout); vm.setBasePassAvailability(BasePassAvailability(physicallyFeasible: true, reasonCode: "operator_confirmed_feasible")); await vm.bindStillCaptureBackend(Backend())
        let binding = acceptedPoseBinding(captureID: "base", pose: first)
        let record = AcceptedCaptureRecord(captureID: "base", sequence: 0, sourceFilename: "base.heic", metadataFilename: "base.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "base", nextSequence: 1, epoch: 0, acceptedIDs: ["base"]))
        let outcome = try await vm.captureAndPersistBasePass(quality: quality, poseBinding: binding, duplicateDecision: useful, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertNotNil(outcome.still)
        XCTAssertEqual(vm.m04BasePass.status, "incomplete")
        let persisted = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("base.json")))
        XCTAssertEqual(persisted.passMetadata?.passID, .base)
        await vm.waitForM04ContextPersistence()
        let persistedContext = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(persistedContext.basePass?.status, "incomplete")
    }

    func testPL0108BasePassSeparatesFeasibleIncompleteAndUnavailableStates() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "base", minimumElevation: -60, maximumElevation: -35)])
        var model = OrbitCoverageModel(configuration: configuration)
        _ = model.observe(captureID: "base-1", poseBinding: acceptedPoseBinding(captureID: "base-1", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: -1, z: -1).values, tracking: .normal)))
        let incomplete = BasePassEvaluation(snapshot: model.snapshot(), availability: BasePassAvailability(physicallyFeasible: true, reasonCode: "operator_confirmed_feasible"), minimumSectorCount: 2)
        XCTAssertEqual(incomplete.status, "incomplete")
        let unavailable = BasePassEvaluation(snapshot: model.snapshot(), availability: BasePassAvailability(physicallyFeasible: false, reasonCode: "object_cannot_be_safely_tilted"))
        XCTAssertEqual(unavailable.status, "unavailable")
        XCTAssertFalse(unavailable.isComplete)
    }

    func testPL0108BasePassHasDistinctSkippedStateAndCompletionDoesNotClaimIt() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "main", minimumElevation: -90, maximumElevation: 90)])
        let snapshot = OrbitCoverageSnapshot(configuration: configuration, capturedSectors: [CoverageSector(ringID: "main", azimuthIndex: 0)], missingSectors: [], duplicateCaptureIDs: [], invalidCaptureIDs: [], observations: [])
        let skipped = BasePassEvaluation(snapshot: snapshot, availability: BasePassAvailability(physicallyFeasible: false, reasonCode: "operator_declined_base", operatorSkipped: true))
        XCTAssertEqual(skipped.status, "skipped")
        XCTAssertFalse(skipped.metadata.required)
        XCTAssertEqual(skipped.metadata.evidenceStatus, "skipped")
        let rings = RingCoverageEvaluation(snapshot: snapshot, policy: StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "main", minimumSectorCount: 1)]))
        let diagnostics = CompletionDiagnostics(rings: rings, base: skipped)
        XCTAssertEqual(diagnostics.status, .skipped)
        XCTAssertEqual(diagnostics.optionalUnavailableAreas, ["base"])
        XCTAssertTrue(diagnostics.guidance.contains("Optional base pass skipped; completion is not claimed"))
    }

    @MainActor
    func testPL0108QualityRejectedBaseCandidateCreatesNoAcceptedEvidence() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([2, 3, 4]), CaptureDimensions(width: 2, height: 1)) }
        }
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "base", minimumElevation: -90, maximumElevation: 90)])
        let preset = PackagingPreset(id: .matteHDPE, version: "base-reject", displayName: "Base Reject", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset)
        await vm.bindStillCaptureBackend(Backend())
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.001, sampleCount: 10, band: .reject, reasonCode: "sharpness_reject")
        let motion = MotionBlurAssessment(risk: .warning, availability: .available, rotationRateMagnitude: 0.5, reasons: ["image_blur_with_motion"])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let framing = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let rejected = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: framing, background: background))
        let pose = acceptedPoseBinding(captureID: "rejected-base", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal))
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "rejected-base")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "rejected-base", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let record = AcceptedCaptureRecord(captureID: "rejected-base", sequence: 0, sourceFilename: "rejected-base.heic", metadataFilename: "rejected-base.json")
        let state = try Data(contentsOf: layout.state)
        let outcome = try await vm.captureAndPersistBasePass(quality: rejected, poseBinding: pose, duplicateDecision: DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate"), record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertFalse(outcome.decision.allowed)
        XCTAssertNil(outcome.still)
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.photoRecords.appendingPathComponent("rejected-base.json").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("rejected-base.heic").path))
    }

    @MainActor
    func testPL0108SkippedBasePassPersistsAndRestoresIntoFreshRuntime() async throws {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "main", minimumElevation: -90, maximumElevation: 90)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "main", minimumSectorCount: 1)])
        let preset = PackagingPreset(id: .matteHDPE, version: "skip-resume", displayName: "Skip Resume", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "skip-resume")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        let pose = acceptedPoseBinding(captureID: "main", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal))
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "main", sequence: 0, sourceFilename: "main.heic", metadataFilename: "main.json", poseBinding: pose))
        vm.skipBasePass(reasonCode: "operator_declined_base")
        await vm.waitForM04ContextPersistence()
        let persisted = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(persisted.basePass?.status, "skipped")
        XCTAssertEqual(persisted.basePass?.guidance, ["operator_declined_base"])
        XCTAssertEqual(persisted.completion?.status, .skipped)

        let fresh = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        fresh.configureM04QualityRuntime(preset: preset, layout: layout)
        if let basePass = persisted.basePass { fresh.restoreBasePass(basePass) }
        if let completion = persisted.completion { fresh.restoreCompletion(completion) }
        XCTAssertEqual(fresh.m04BasePass.status, "skipped")
        XCTAssertEqual(fresh.m04Completion.status, .skipped)
        XCTAssertTrue(fresh.m04Completion.guidance.contains("Optional base pass skipped; completion is not claimed"))
    }

    func testPL0109CompletionDiagnosticsNeverHidesMandatoryMissingAreas() {
        let ring = RingCoverageEvaluation(snapshot: OrbitCoverageSnapshot(configuration: OrbitCoverageConfiguration(), capturedSectors: [CoverageSector(ringID: "lower", azimuthIndex: 0)], missingSectors: [CoverageSector(ringID: "middle", azimuthIndex: 0)], duplicateCaptureIDs: [], invalidCaptureIDs: [], observations: []), policy: StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "lower", minimumSectorCount: 1), RingCoverageRequirement(ringID: "middle", minimumSectorCount: 1)]))
        let base = BasePassEvaluation(snapshot: OrbitCoverageSnapshot(configuration: OrbitCoverageConfiguration(), capturedSectors: [], missingSectors: [], duplicateCaptureIDs: [], invalidCaptureIDs: [], observations: []), availability: BasePassAvailability(physicallyFeasible: false, reasonCode: "base_view_unavailable"))
        let diagnostics = CompletionDiagnostics(rings: ring, base: base)
        XCTAssertEqual(diagnostics.status, .incomplete)
        XCTAssertTrue(diagnostics.mandatoryMissingAreas.contains("middle"))
        XCTAssertTrue(diagnostics.optionalUnavailableAreas.contains("base"))
        XCTAssertLessThan(diagnostics.score, 1)
    }

    func testPL0109CompletionDiagnosticsDistinguishesCompleteAndUnavailableEvidence() {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "lower", minimumElevation: -90, maximumElevation: 90)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "lower", minimumSectorCount: 1)])
        let completeSnapshot = OrbitCoverageSnapshot(configuration: configuration, capturedSectors: [CoverageSector(ringID: "lower", azimuthIndex: 0)], missingSectors: [], duplicateCaptureIDs: [], invalidCaptureIDs: [], observations: [])
        let complete = CompletionDiagnostics(rings: RingCoverageEvaluation(snapshot: completeSnapshot, policy: policy))
        XCTAssertEqual(complete.status, .complete)
        XCTAssertEqual(complete.score, 1)
        let unavailableCoverage = OrbitCoverageModel(configuration: OrbitCoverageConfiguration(rings: [])).snapshot()
        let unavailableRings = RingCoverageEvaluation(snapshot: unavailableCoverage, policy: StandardBottleCoveragePolicy(requirements: []))
        let unavailable = CompletionDiagnostics(rings: unavailableRings)
        XCTAssertEqual(unavailable.status, .unavailable)
        XCTAssertEqual(unavailable.score, 0)
    }

    @MainActor
    func testPL0109ActiveCompletionPropagatesAndPersistsWithOptionalBaseState() async throws {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 2, rings: [CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 10)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "middle", minimumSectorCount: 1)])
        let preset = PackagingPreset(id: .matteHDPE, version: "test", displayName: "Test", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "completion")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        XCTAssertEqual(vm.m04Completion.status, .incomplete)
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("middle"))
        vm.setBasePassAvailability(BasePassAvailability(physicallyFeasible: false, reasonCode: "base_unavailable"))
        await vm.waitForM04ContextPersistence()
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(loaded.completion, vm.m04Completion)
        XCTAssertTrue(loaded.completion?.mandatoryMissingAreas.contains("middle") == true)
        let optionalBase = BasePassEvaluation(snapshot: vm.m04Coverage, availability: BasePassAvailability(physicallyFeasible: false, reasonCode: "base_unavailable"))
        let optionalDiagnostics = CompletionDiagnostics(rings: vm.m04RingCoverage, base: optionalBase)
        XCTAssertTrue(optionalDiagnostics.optionalUnavailableAreas.contains("base"))
    }

    @MainActor
    func testPL0109MixedRequiredDetailPassesAndFreshRuntimeRestoreAreDeterministic() async throws {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "main", minimumElevation: -90, maximumElevation: 90)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "main", minimumSectorCount: 1)])
        let preset = PackagingPreset(id: .matteHDPE, version: "mixed-resume", displayName: "Mixed Resume", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "mixed-resume")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let framing = FramingMetric(availability: .available, objectFraction: 0.2, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: framing, background: background))
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
        _ = vm.evaluateDetailPass(passID: .shoulder, quality: quality, framing: framing, poseBinding: nil, duplicateDecision: useful)
        _ = vm.evaluateDetailPass(passID: .closure, quality: quality, framing: framing, poseBinding: nil, duplicateDecision: useful)
        func record(_ captureID: String, azimuth: Double) -> AcceptedCaptureRecord {
            let radians = azimuth * Double.pi / 180
            let pose = PoseSample(timestamp: Double(captureID.count), transform: CoordinateTransform.translation(x: sin(radians), y: tan(20 * Double.pi / 180), z: -cos(radians)).values, tracking: .normal)
            return AcceptedCaptureRecord(captureID: captureID, sequence: captureID.count, sourceFilename: "\(captureID).heic", metadataFilename: "\(captureID).json", poseBinding: acceptedPoseBinding(captureID: captureID, pose: pose), passMetadata: CapturePassMetadata(passID: .neck, required: true, evidenceStatus: "accepted"))
        }
        _ = vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: "main", sequence: 0, sourceFilename: "main.heic", metadataFilename: "main.json", poseBinding: acceptedPoseBinding(captureID: "main", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0, z: -1).values, tracking: .normal))))
        _ = vm.recordAcceptedCaptureCoverage(record("neck-one", azimuth: 0))
        _ = vm.recordAcceptedCaptureCoverage(record("neck-two", azimuth: 90))
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("shoulder"))
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("closure"))
        XCTAssertEqual(vm.m04Completion.mandatoryMissingAreas, ["closure", "shoulder"])
        XCTAssertEqual(vm.m04Completion.guidance, ["Capture missing closure coverage", "Capture missing shoulder coverage", "Optional base pass unavailable; completion is not claimed"])
        XCTAssertEqual(vm.m04DetailGuidance, ["Capture missing closure detail sectors", "Capture missing shoulder detail sectors"])
        XCTAssertFalse(vm.m04Completion.mandatoryMissingAreas.contains("neck"))
        XCTAssertEqual(vm.m04Completion.score, 0.5, accuracy: 0.000001)

        await vm.waitForM04ContextPersistence()
        let persisted = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(persisted.completion, vm.m04Completion)
        XCTAssertEqual(Set(persisted.completion?.mandatoryMissingAreas ?? []), Set(["shoulder", "closure"]))

        let fresh = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        fresh.configureM04QualityRuntime(preset: preset, layout: layout)
        if let basePass = persisted.basePass { fresh.restoreBasePass(basePass) }
        if let completion = persisted.completion { fresh.restoreCompletion(completion) }
        XCTAssertEqual(fresh.m04Completion, persisted.completion)
        XCTAssertEqual(Set(fresh.m04Completion.mandatoryMissingAreas), Set(["shoulder", "closure"]))
        XCTAssertEqual(fresh.m04Completion.score, 0.5, accuracy: 0.000001)
    }

    @MainActor
    func testPL0109DetailPassStateRoundTripsSurvivesRecomputeAndFailsClosed() async throws {
        let configuration = OrbitCoverageConfiguration(azimuthBinCount: 1, rings: [CoverageRingDefinition(id: "main", minimumElevation: -90, maximumElevation: 90)])
        let policy = StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "main", minimumSectorCount: 1)])
        let preset = PackagingPreset(id: .matteHDPE, version: "detail-state-resume", displayName: "Detail State Resume", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: configuration, ringRequirements: policy), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "detail-state-resume")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))

        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept")
        let motion = MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: [])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let framing = FramingMetric(availability: .available, objectFraction: 0.2, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: framing, background: background))
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
        _ = vm.evaluateDetailPass(passID: .shoulder, quality: quality, framing: framing, poseBinding: nil, duplicateDecision: useful)
        _ = vm.evaluateDetailPass(passID: .closure, quality: quality, framing: framing, poseBinding: nil, duplicateDecision: useful)
        func record(_ captureID: String, azimuth: Double, passID: CapturePassID? = .neck) -> AcceptedCaptureRecord {
            let radians = azimuth * Double.pi / 180
            let pose = PoseSample(timestamp: Double(captureID.count), transform: CoordinateTransform.translation(x: sin(radians), y: tan(20 * Double.pi / 180), z: -cos(radians)).values, tracking: .normal)
            let metadata = passID.map { CapturePassMetadata(passID: $0, required: true, evidenceStatus: "accepted") }
            return AcceptedCaptureRecord(captureID: captureID, sequence: captureID.count, sourceFilename: "\(captureID).heic", metadataFilename: "\(captureID).json", poseBinding: acceptedPoseBinding(captureID: captureID, pose: pose), passMetadata: metadata)
        }
        _ = vm.recordAcceptedCaptureCoverage(record("main", azimuth: 0, passID: nil))
        _ = vm.recordAcceptedCaptureCoverage(record("neck-one", azimuth: 0))
        _ = vm.recordAcceptedCaptureCoverage(record("neck-two", azimuth: 90))
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("shoulder"))
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("closure"))
        XCTAssertFalse(vm.m04Completion.mandatoryMissingAreas.contains("neck"))
        XCTAssertEqual(vm.m04Completion.score, 0.5, accuracy: 0.000001)

        await vm.waitForM04ContextPersistence()
        let persisted = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(persisted.detailPasses?.count, 3)
        XCTAssertEqual(persisted.completion, vm.m04Completion)

        let fresh = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        fresh.configureM04QualityRuntime(preset: preset, layout: layout)
        XCTAssertTrue(fresh.restoreM04OrbitCoverage(persisted.orbitCoverage))
        XCTAssertTrue(fresh.restoreM04DetailPassState(persisted.detailPasses))
        XCTAssertEqual(fresh.m04Completion, persisted.completion)
        XCTAssertEqual(Set(fresh.m04Completion.mandatoryMissingAreas), Set(["shoulder", "closure"]))
        XCTAssertEqual(fresh.m04Completion.mandatoryMissingAreas, ["closure", "shoulder"])
        XCTAssertEqual(fresh.m04Completion.guidance, ["Capture missing closure coverage", "Capture missing shoulder coverage", "Optional base pass unavailable; completion is not claimed"])
        XCTAssertEqual(fresh.m04DetailGuidance, ["Capture missing closure detail sectors", "Capture missing shoulder detail sectors"])
        XCTAssertEqual(fresh.m04Completion.score, 0.5, accuracy: 0.000001)

        _ = fresh.recordAcceptedCaptureCoverage(record("post-resume", azimuth: 0, passID: nil))
        XCTAssertEqual(Set(fresh.m04Completion.mandatoryMissingAreas), Set(["shoulder", "closure"]))
        XCTAssertEqual(fresh.m04Completion.score, 0.5, accuracy: 0.000001)
        await fresh.waitForM04ContextPersistence()

        let legacyRoot = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: legacyRoot) }
        let legacyLayout = SessionStorageLayout(root: legacyRoot, sessionID: "legacy-detail-state")
        try await M04SessionContextStore(layout: legacyLayout).persist(M04ScanContext(preset: preset))
        let legacy = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        legacy.configureM04QualityRuntime(preset: preset, layout: legacyLayout)
        let legacyContext = try await M04SessionContextStore(layout: legacyLayout).load()
        XCTAssertFalse(legacy.restoreM04DetailPassState(legacyContext.detailPasses))
        XCTAssertTrue(legacy.m04Completion.mandatoryMissingAreas.contains("shoulder"))
        XCTAssertTrue(legacy.m04Completion.mandatoryMissingAreas.contains("neck"))
        XCTAssertTrue(legacy.m04Completion.mandatoryMissingAreas.contains("closure"))

        let corrupt = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        corrupt.configureM04QualityRuntime(preset: preset, layout: layout)
        let corruptStates = persisted.detailPasses.map { Array($0.dropLast()) }
        XCTAssertFalse(corrupt.restoreM04DetailPassState(corruptStates))
        XCTAssertTrue(corrupt.m04Completion.mandatoryMissingAreas.contains("neck"))
        XCTAssertFalse(corrupt.m04Completion.mandatoryMissingAreas.isEmpty)
    }

    func testPL0110ManualCaptureAllowsQualityWarningButNeverSafetyOrEvidenceBypass() {
        let sharp = SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.001, sampleCount: 10, band: .reject, reasonCode: "sharpness_reject")
        let motion = MotionBlurAssessment(risk: .warning, availability: .available, rotationRateMagnitude: 0.5, reasons: ["image_blur_with_motion"])
        let clip = ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: [])
        let frame = FramingMetric(availability: .available, objectFraction: 0.3, bounds: nil, margins: [:], band: .acceptable, reasons: [])
        let background = BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharp, motionBlur: motion, highlightClipping: clip, shadowClipping: clip, framing: frame, background: background))
        let admission = CaptureAdmissionController()
        let automatic = AutoCaptureDecision(allowed: false, reasons: ["auto_capture_quality_reject"])
        let input = ManualCaptureInput(automaticDecision: automatic, quality: quality, admission: admission, cameraReady: true, sessionReady: true, sourceIntegrityReady: true, metadataReady: true, poseEvidenceReady: true)
        let allowed = ManualCaptureCoordinator.evaluate(input)
        XCTAssertTrue(allowed.allowed)
        XCTAssertTrue(allowed.warnings.contains("manual_capture_override"))
        XCTAssertFalse(ManualCaptureCoordinator.evaluate(ManualCaptureInput(automaticDecision: automatic, quality: quality, admission: admission, cameraReady: false, sessionReady: true, sourceIntegrityReady: true, metadataReady: true, poseEvidenceReady: true)).allowed)
        XCTAssertTrue(ManualCaptureCoordinator.evaluate(ManualCaptureInput(automaticDecision: automatic, quality: quality, admission: admission, cameraReady: true, sessionReady: true, sourceIntegrityReady: true, metadataReady: true, poseEvidenceReady: false)).blockingReasons.contains("pose_evidence_unavailable"))
    }

    @MainActor
    func testPL0110ManualCaptureUsesSharedTransactionPersistsOverrideAndRearmsAutoCooldown() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([4, 5, 6]), CaptureDimensions(width: 2, height: 1)) }
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "manual")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "manual", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let vm = CaptureRuntimeViewModel(trackingService: SequenceTrackingService([TrackingQualityClassifier.classify(state: .normal)]), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        await vm.bindStillCaptureBackend(Backend())
        let frame = QualityImageFrame(width: 10, height: 10, luminance: (0..<100).map { (($0 / 10 + $0 % 10) % 2 == 0) ? 0.2 : 0.8 }, objectMask: (0..<100).map { index in let x = index % 10; let y = index / 10; return (2...7).contains(x) && (2...7).contains(y) })
        let evaluation = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "manual", captureID: "candidate", sequence: 0, monotonicTimestamp: 10, frame: frame))
        XCTAssertEqual(evaluation.quality.decision, .accept)
        let record = AcceptedCaptureRecord(captureID: "manual-capture", sequence: 0, sourceFilename: "manual-capture.heic", metadataFilename: "manual-capture.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "manual", nextSequence: 1, epoch: 0, acceptedIDs: ["manual-capture"]))
        let outcome = try await vm.captureAndPersistManual(captureID: "manual-capture", monotonicTimestamp: 10, cameraReady: true, sessionReady: true, sourceIntegrityReady: true, metadataReady: true, poseEvidenceReady: true, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertTrue(outcome.decision.allowed)
        XCTAssertTrue(outcome.decision.warnings.contains("manual_capture_override"))
        XCTAssertNotNil(outcome.still)
        let persisted = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("manual-capture.json")))
        XCTAssertEqual(persisted.manualAudit?.warnings, outcome.decision.warnings)
        let logs = try await QualityCandidateLogStore(layout: layout).snapshot()
        XCTAssertTrue(logs.contains { $0.manualAudit?.warnings.contains("manual_capture_override") == true })
        let cooldown = await vm.requestAutoCapture(captureID: "auto-after-manual", monotonicTimestamp: 10.1)
        XCTAssertTrue(cooldown.decision.reasons.contains("auto_capture_cooldown") || cooldown.decision.reasons.contains("pose_ineligible"))
    }

    @MainActor
    func testPL0110ManualCaptureRejectedHardBlockIsLoggedWithoutWritingAcceptedRecord() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "manual-block")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "manual-block", packageName: "Bottle", packageType: .bottle, captureMode: .guidedOrbit))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        let frame = QualityImageFrame(width: 10, height: 10, luminance: [Double](repeating: 0.5, count: 100), objectMask: (0..<100).map { $0 == 44 })
        _ = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "manual-block", captureID: "candidate", sequence: 0, monotonicTimestamp: 10, frame: frame))
        let record = AcceptedCaptureRecord(captureID: "blocked", sequence: 0, sourceFilename: "blocked.heic", metadataFilename: "blocked.json")
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "manual-block", nextSequence: 1, epoch: 0, acceptedIDs: ["blocked"]))
        let outcome = try await vm.captureAndPersistManual(captureID: "blocked", monotonicTimestamp: 10, cameraReady: false, sessionReady: true, sourceIntegrityReady: true, metadataReady: true, poseEvidenceReady: true, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertFalse(outcome.decision.allowed)
        XCTAssertTrue(outcome.decision.blockingReasons.contains("camera_not_ready"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.photoRecords.appendingPathComponent("blocked.json").path))
        let qualityLog = try await QualityCandidateLogStore(layout: layout).snapshot()
        XCTAssertTrue(qualityLog.contains { $0.manualAudit?.blockingReasons.contains("camera_not_ready") == true })
    }

    func testLiveQualityFrameSamplerNormalizesLumaPlane() throws {
        // Full range (420f): luma = column index, so each 2x2 output cell averages to 2c + 0.5.
        let full = try XCTUnwrap(makeLumaPixelBuffer(width: 128, height: 96, format: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange) { x, _ in UInt8(x) })
        let frame = LiveQualityFrameSampler.qualityFrame(from: full)
        XCTAssertEqual(frame.width, 64)
        XCTAssertEqual(frame.height, 48)
        XCTAssertTrue(frame.isAvailable)
        XCTAssertNil(frame.objectMask)
        for row in [0, 23, 47] {
            for cell in [0, 1, 31, 63] { XCTAssertEqual(frame.luminance[row * 64 + cell], (Double(2 * cell) + 0.5) / 255, accuracy: 1e-12) }
        }
        // Video range (420v): nominal black 16 maps to 0 and nominal white 235 to 1.
        let video = try XCTUnwrap(makeLumaPixelBuffer(width: 128, height: 96, format: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange) { x, _ in x < 64 ? 16 : 235 })
        let videoFrame = LiveQualityFrameSampler.qualityFrame(from: video)
        XCTAssertEqual(videoFrame.luminance[0], 0, accuracy: 1e-12)
        XCTAssertEqual(videoFrame.luminance[63], 1, accuracy: 1e-12)
        // Unsupported pixel formats are unavailable, never guessed.
        var bgra: CVPixelBuffer?
        XCTAssertEqual(CVPixelBufferCreate(kCFAllocatorDefault, 128, 96, kCVPixelFormatType_32BGRA, nil, &bgra), kCVReturnSuccess)
        let unsupported = try XCTUnwrap(bgra)
        XCTAssertEqual(LiveQualityFrameSampler.qualityFrame(from: unsupported), .unavailable)
    }

    /// Synthetic wiring proof only (fake still bytes, synthetic luma, injected pose): it does
    /// not claim device image quality, ARKit tracking behaviour or physical accuracy.
    @MainActor
    func testManualCaptureEndToEndFromLiveFrameToFinalizedPackScan() async throws {
        struct Backend: TimestampedStillPhotoBackend, Sendable {
            let bytes: Data
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (bytes, CaptureDimensions(width: 8, height: 6)) }
            func lastCaptureMonotonicTimestamp() async -> TimeInterval? { 20.0 }
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        // Same steps as ContentView's New Scan onStart.
        let draft = NewScanDraft(sessionID: "e2e-manual", packageName: "Bottle", packageType: .bottle, captureMode: .freehand, presetID: .matteHDPE)
        let layout = SessionStorageLayout(root: root, sessionID: draft.sessionID)
        try await ScanSessionStore(layout: layout).create(draft)
        let preset = PackagingPresetCatalog.preset(for: draft.presetID ?? .matteHDPE)
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        vm.startLiveCandidateLoop()
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset, preparationAcknowledged: false, treatmentMode: nil, preflight: nil, basePass: vm.m04BasePass, completion: vm.m04Completion, qualityGuidance: vm.m04QualityGuidanceState, asymmetricCoverage: vm.m04AsymmetricCoverage, turntableCoverage: vm.m04TurntableCoverage))
        await ActiveScanSessionRegistry().install(ActiveScanSession(draft: draft, state: PersistedSessionState(sessionID: draft.sessionID, nextSequence: 0, epoch: 0, acceptedIDs: [])))
        let jpeg = try XCTUnwrap(makeJPEGFixture(width: 8, height: 6))
        await vm.bindStillCaptureBackend(Backend(bytes: jpeg))
        // Object center at (1, 0, 1); camera 0.5 m further along +Z and 0.1 m up: h10 ring
        // (about 11 deg), azimuth 180 deg around the object (another wedge around the AR origin).
        let centerSet = await vm.setObjectCenter(ObjectCenter(position: [1, 0, 1], method: "test_injected", worldIdentity: "test-world"))
        XCTAssertTrue(centerSet)
        var poses = PoseBuffer()
        poses.append(orbitPose(1, 0.1, 1.5, timestamp: 19.9))
        poses.append(orbitPose(1, 0.1, 1.5, timestamp: 20.0))
        let poseSnapshot = poses
        let checker = try XCTUnwrap(makeLumaPixelBuffer(width: 128, height: 96, format: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange) { x, y in (x / 8 + y / 8) % 2 == 0 ? 60 : 190 })
        let liveFrame = LiveQualityFrameSampler.qualityFrame(from: checker)
        vm.bindLiveCandidateSources(frame: { (frame: liveFrame, timestamp: 19.9) }, poses: { poseSnapshot })

        // The real loop ticks (first tick runs immediately); bounded wait of 2 s.
        vm.startLiveCandidateLoop()
        for _ in 0..<40 where vm.m04Evaluation == nil { try await Task.sleep(nanoseconds: 50_000_000) }
        vm.stopLiveCandidateLoop()
        let evaluation = try XCTUnwrap(vm.m04Evaluation, "live loop never analyzed the injected frame")
        // Heat: live ticks are not written to the candidate log.
        let liveLog = try await QualityCandidateLogStore(layout: layout).snapshot()
        XCTAssertTrue(liveLog.isEmpty)
        XCTAssertTrue(evaluation.input.frame.isAvailable)
        XCTAssertEqual(evaluation.input.pose?.aligned.status, "available")
        XCTAssertEqual(evaluation.quality.metrics.framing.band, .unavailable)
        // Candidate sequence keeps increasing across loop restarts.
        let nextTick = await vm.analyzeLiveCandidateFrame()
        let nextEvaluation = try XCTUnwrap(nextTick)
        XCTAssertGreaterThan(nextEvaluation.input.sequence, evaluation.input.sequence)

        // Evidence older than 2 s (uptime domain) is refused and nothing is written.
        let stale = await vm.requestManualCapture(captureID: "stale", monotonicTimestamp: 19.9 + 2.5)
        XCTAssertEqual(stale.decision.blockingReasons, ["live_frame_stale"])
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.photoRecords.appendingPathComponent("stale.json").path))

        // Two overlapping taps: one runs, the other is refused (or, if the first already
        // finished, both commit with distinct sequences). Never a duplicate sequence.
        async let firstTap = vm.requestManualCapture(captureID: "manual-1", monotonicTimestamp: 20.0)
        async let secondTap = vm.requestManualCapture(captureID: "manual-2", monotonicTimestamp: 20.0)
        let taps = await [(id: "manual-1", outcome: firstTap), (id: "manual-2", outcome: secondTap)]
        let allowedTaps = taps.filter { $0.outcome.decision.allowed }
        let refusedTaps = taps.filter { $0.outcome.decision.blockingReasons == ["capture_in_flight"] }
        XCTAssertTrue((allowedTaps.count == 1 && refusedTaps.count == 1) || allowedTaps.count == 2, "\(taps.map { $0.outcome.decision.blockingReasons })")
        XCTAssertTrue(allowedTaps.allSatisfy { $0.outcome.still != nil })
        XCTAssertTrue(allowedTaps.allSatisfy { $0.outcome.decision.warnings.contains("framing_object_region_unavailable") })
        XCTAssertFalse(vm.manualCaptureInFlight)

        // A later sequential capture reads the state the previous capture committed.
        let third = await vm.requestManualCapture(captureID: "manual-3", monotonicTimestamp: 20.0)
        XCTAssertTrue(third.decision.allowed, "\(third.decision.blockingReasons)")
        XCTAssertEqual(vm.captureToast?.text, "Saved, but this wedge was already covered — go to the blue wedge")
        let acceptedIDs = allowedTaps.map(\.id) + ["manual-3"]
        let state = try JSONDecoder().decode(PersistedSessionState.self, from: Data(contentsOf: layout.state))
        XCTAssertEqual(state.nextSequence, acceptedIDs.count)
        XCTAssertEqual(Set(state.acceptedIDs), Set(acceptedIDs))
        XCTAssertEqual(state.acceptedIDs.count, acceptedIDs.count)
        let records = try FileManager.default.contentsOfDirectory(at: layout.photoRecords, includingPropertiesForKeys: nil).filter { $0.pathExtension == "json" }.map { try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: $0)) }
        XCTAssertEqual(records.map(\.sequence).sorted(), Array(0..<acceptedIDs.count))
        XCTAssertEqual(records.first { $0.captureID == "manual-3" }?.sequence, acceptedIDs.count - 1)
        XCTAssertTrue(records.allSatisfy { $0.poseBinding?.aligned.status == "available" && $0.manualAudit?.allowed == true })
        for id in acceptedIDs { XCTAssertTrue(FileManager.default.fileExists(atPath: layout.images.appendingPathComponent("\(id).heic").path)) }
        let photos = try JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: Data(contentsOf: layout.photoMetadata))
        XCTAssertEqual(Set(photos.photos.map(\.imagePath)), Set(acceptedIDs.map { "images/\($0).heic" }))
        XCTAssertEqual(vm.m04Coverage.capturedSectors, [CoverageSector(ringID: "h10", azimuthIndex: 8)])

        let destination = root.appendingPathComponent("exports/e2e-manual.packscan")
        let pickup = root.appendingPathComponent("documents-pickup", isDirectory: true)
        let finalization = try await ProductionScanFinalizeAction(root: root, sharedCopyDirectory: pickup).finalize(sessionID: draft.sessionID, destination: destination)
        XCTAssertEqual(finalization.state, .exported)
        XCTAssertTrue(FileManager.default.fileExists(atPath: destination.path))
        // The PC/Files-app pickup copy is byte-identical to the committed package.
        XCTAssertEqual(try Data(contentsOf: pickup.appendingPathComponent("e2e-manual.packscan")), try Data(contentsOf: destination))
        let history = await LocalScanHistoryStore(root: root).load()
        XCTAssertEqual(history.first { $0.id == draft.sessionID }?.exportState, "exported")

        // Finalize ends the live session: nothing more can be captured into it.
        vm.endActiveSession(sessionID: draft.sessionID)
        XCTAssertFalse(vm.m04CoverageActive)
        let afterFinalize = await vm.requestManualCapture(captureID: "after-finalize", monotonicTimestamp: 20.0)
        XCTAssertEqual(afterFinalize.decision.blockingReasons, ["session_not_ready"])
    }

    /// M2: gallery delete and retake keep metadata/photos.json bound to the records.
    func testGalleryDeleteAndRetakeKeepPhotoMetadataFinalizable() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "gallery-photos")
        let session = ScanSessionStore(layout: layout)
        try await session.create(NewScanDraft(sessionID: "gallery-photos", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let landscape = try XCTUnwrap(makeJPEGFixture(width: 8, height: 6))
        let photoStore = AcceptedPhotoMetadataStore(sourceRoot: layout.images, metadataURL: layout.photoMetadata)
        let lens = CameraLensIdentity(identifier: "test", position: .back, kind: .wideAngle)
        for (index, id) in ["a", "b"].enumerated() {
            let record = AcceptedCaptureRecord(captureID: id, sequence: index, sourceFilename: "\(id).heic", metadataFilename: "\(id).json")
            let state = PersistedSessionState(sessionID: "gallery-photos", nextSequence: index + 1, epoch: 0, acceptedIDs: Array(["a", "b"].prefix(index + 1)))
            try await session.storeAcceptedCapture(source: landscape, record: record, metadata: try JSONEncoder().encode(record), state: try JSONEncoder().encode(state))
            let dimensions = CaptureDimensions(width: 8, height: 6)
            let source = try OriginalSourceRecord.fromSource(captureID: id, filename: "\(id).heic", dimensions: dimensions, orientation: "landscape", bytes: landscape)
            let metadata = PhotoCaptureMetadata(photoID: id, imagePath: "images/\(id).heic", sequence: index, originalFilename: "\(id).heic", pixelDimensions: dimensions, orientation: "landscape", lensIdentity: lens, focalLengthMM: SourceMeasurement(status: .unavailable), exposureSeconds: SourceMeasurement(status: .unavailable), iso: SourceMeasurement(status: .unavailable), whiteBalanceKelvin: SourceMeasurement(status: .unavailable), captureTimestamp: Date(timeIntervalSince1970: 0))
            try await photoStore.appendForCommittedSource(metadata: metadata, source: source, bytes: landscape)
        }
        func photoPaths() throws -> [String] { try JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: Data(contentsOf: layout.photoMetadata)).photos.map(\.imagePath).sorted() }
        let gallery = SessionGalleryStore(layout: layout)

        try await gallery.delete(id: "a", confirmed: true)
        XCTAssertEqual(try photoPaths(), ["images/b.heic"])
        let afterDelete = try await ProductionScanFinalizeAction(root: root).finalize(sessionID: "gallery-photos", destination: root.appendingPathComponent("exports/after-delete.packscan"))
        XCTAssertEqual(afterDelete.state, .exported)

        let portrait = try XCTUnwrap(makeJPEGFixture(width: 6, height: 8))
        let replacement = AcceptedCaptureRecord(captureID: "c", sequence: 2, sourceFilename: "c.heic", metadataFilename: "c.json")
        try await gallery.retake(replacing: "b", source: portrait, record: replacement, metadata: try JSONEncoder().encode(replacement))
        let document = try JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: Data(contentsOf: layout.photoMetadata))
        XCTAssertEqual(document.photos.map(\.imagePath), ["images/c.heic"])
        XCTAssertEqual(document.photos.first?.pixelDimensions, CaptureDimensions(width: 6, height: 8))
        XCTAssertEqual(document.photos.first?.orientation.value, .portrait)
        XCTAssertEqual(document.photos.first?.focalLengthMM.status, .unavailable)
        let afterRetake = try await ProductionScanFinalizeAction(root: root).finalize(sessionID: "gallery-photos", destination: root.appendingPathComponent("exports/after-retake.packscan"))
        XCTAssertEqual(afterRetake.state, .exported)
    }

    @MainActor
    func testManualCaptureWithoutLiveFrameIsBlockedWithExplanatoryReason() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        let noSession = await vm.requestManualCapture(captureID: "early")
        XCTAssertEqual(noSession.decision.blockingReasons, ["session_not_ready"])
        let layout = SessionStorageLayout(root: root, sessionID: "no-frame")
        try await ScanSessionStore(layout: layout).create(NewScanDraft(sessionID: "no-frame", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        let backend = CountingStillPhotoBackend()
        await vm.bindStillCaptureBackend(backend)
        // No production camera frame source is bound (Simulator): the loop and tick are no-ops.
        vm.startLiveCandidateLoop()
        let tick = await vm.analyzeLiveCandidateFrame()
        XCTAssertNil(tick)
        let blocked = await vm.requestManualCapture(captureID: "no-frame-capture")
        XCTAssertFalse(blocked.decision.allowed)
        XCTAssertNil(blocked.still)
        XCTAssertTrue(blocked.decision.blockingReasons.contains("live_frame_unavailable"))
        XCTAssertEqual(vm.manualCaptureDecision, blocked.decision)
        XCTAssertTrue(ContentView.manualBlockHint("live_frame_unavailable").contains("point the camera"))
        let requests = await backend.requestCount
        XCTAssertEqual(requests, 0)
        XCTAssertFalse(FileManager.default.fileExists(atPath: layout.photoRecords.appendingPathComponent("no-frame-capture.json").path))
        vm.stopLiveCandidateLoop()
    }

    #if canImport(SwiftUI) && canImport(UIKit)
    /// Layout evidence: the real ContentView, hosted in a window on the Simulator's scene with
    /// coverage active, keeps Manual Capture fully inside the safe area. Screenshots are kept
    /// as attachments for visual review (Simulator rendering, not a device photo).
    @MainActor
    func testMainScreenKeepsManualCaptureButtonInsideSafeAreaWithCoverageActive() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "layout-proof")
        try await ScanSessionStore(layout: layout).create(NewScanDraft(sessionID: "layout-proof", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        // The injected tracking pose sits at the AR origin; with the object center at
        // (0.6, -0.1, 0) the camera is at azimuth 270 deg, h10 ring (~9.5 deg), so the dial shows a dot.
        let vm = CaptureRuntimeViewModel(trackingService: SequenceTrackingService([TrackingQualityClassifier.classify(state: .normal)]), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false)
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        let centerSet = await vm.setObjectCenter(ObjectCenter(position: [0.6, -0.1, 0], method: "test_injected", worldIdentity: "layout-world"))
        XCTAssertTrue(centerSet)
        // Device worst case: a live quality readout and manual blocking reasons are both on screen.
        let frame64 = QualityImageFrame(width: 64, height: 48, luminance: Array(repeating: 0.5, count: 64 * 48))
        _ = await vm.analyzeM04Candidate(sessionID: "layout-proof", captureID: "layout-candidate", sequence: 0, monotonicTimestamp: ProcessInfo.processInfo.systemUptime, frame: frame64)
        _ = await vm.requestManualCapture()
        XCTAssertNotNil(vm.m04Evaluation)
        XCTAssertFalse(vm.manualCaptureDecision?.blockingReasons.isEmpty ?? true)
        // Before the first tracking refresh the live observation exists but is unplaced
        // (pose_unavailable); start the runtime (as ContentView's .task does; start is
        // idempotent) so the injected pose is mapped before the layout is measured.
        await vm.start()
        XCTAssertEqual(vm.m04LiveObservation?.sector, CoverageSector(ringID: "h10", azimuthIndex: 12))
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let recorder = LayoutFrameRecorder()
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: ContentView(runtime: vm, onLayoutFrame: { key, frame in recorder.frames[key] = frame }))
        window.makeKeyAndVisible()
        window.layoutIfNeeded()
        for _ in 0..<40 where recorder.frames["manualCapture"] == nil || recorder.frames["guidanceDial"] == nil || vm.m04LiveObservation?.sector == nil { try await Task.sleep(nanoseconds: 50_000_000) }
        try await Task.sleep(nanoseconds: 300_000_000)
        window.layoutIfNeeded()
        let frame = try XCTUnwrap(recorder.frames["manualCapture"], "Manual Capture button was never laid out")
        let dial = try XCTUnwrap(recorder.frames["guidanceDial"], "Guidance dial was never laid out")
        let safeArea = window.bounds.inset(by: window.safeAreaInsets)
        XCTAssertTrue(vm.m04CoverageActive)
        XCTAssertGreaterThan(frame.width, 0)
        XCTAssertGreaterThan(frame.height, 0)
        XCTAssertTrue(safeArea.contains(frame), "Manual Capture frame \(frame) is not inside the safe area \(safeArea) of window \(window.bounds)")
        XCTAssertGreaterThan(dial.height, 100)
        XCTAssertTrue(safeArea.contains(dial), "Guidance dial frame \(dial) is not inside the safe area \(safeArea)")
        XCTAssertLessThan(dial.maxY, frame.minY, "the dial sits above the capture button")
        XCTAssertEqual(vm.m04LiveObservation?.sector, CoverageSector(ringID: "h10", azimuthIndex: 12))
        XCTAssertNotEqual(vm.m04Instruction, .setObjectCenter)
        // The crosshair (full-screen centre) must stay visible: no panel may cover it.
        let crosshairZone = CGRect(x: window.bounds.midX - 30, y: window.bounds.midY - 30, width: 60, height: 60)
        let top = try XCTUnwrap(recorder.frames["topOverlay"], "Top overlay was never laid out")
        let bottom = try XCTUnwrap(recorder.frames["bottomControls"], "Bottom controls were never laid out")
        XCTAssertGreaterThan(top.height, 100)
        XCTAssertGreaterThan(bottom.height, 100)
        XCTAssertFalse(top.intersects(crosshairZone), "top overlay \(top) covers the crosshair \(crosshairZone)")
        XCTAssertFalse(bottom.intersects(crosshairZone), "bottom controls \(bottom) cover the crosshair \(crosshairZone)")
        XCTAssertTrue(top.insetBy(dx: -1, dy: -1).contains(dial), "guidance panel \(dial) is not fully visible in the top overlay \(top)")
        XCTAssertTrue(bottom.insetBy(dx: -1, dy: -1).contains(frame), "Manual Capture \(frame) is not inside the bottom controls \(bottom)")
        attachSnapshot(of: window, named: "main-screen-coverage-active")
        window.isHidden = true
        window.rootViewController = nil
        await vm.stop()

        // Device worst case before the center is set (iPhone report): the long set-center
        // instruction, the longest rejection message and a three-line health warning
        // (hot device, low storage, low battery) must not cover the crosshair either.
        let unsetVM = CaptureRuntimeViewModel(trackingService: SequenceTrackingService([TrackingQualityClassifier.classify(state: .normal)]), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: WarningDeviceHealthProvider()), automaticallyPoll: false)
        unsetVM.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        unsetVM.bindObjectCenterSources(center: { nil }, worldIdentity: { "layout-world" })
        let unsetResult = await unsetVM.setObjectCenterFromScreenCenter()
        XCTAssertFalse(unsetResult)
        XCTAssertTrue(unsetVM.objectCenterMessage?.hasPrefix("No table surface found") ?? false)
        _ = await unsetVM.analyzeM04Candidate(sessionID: "layout-proof", captureID: "layout-unset", sequence: 0, monotonicTimestamp: ProcessInfo.processInfo.systemUptime, frame: frame64)
        _ = await unsetVM.requestManualCapture()
        XCTAssertTrue(unsetVM.manualCaptureDecision?.blockingReasons.contains("object_center_unset") ?? false)
        await unsetVM.start()
        XCTAssertNotNil(unsetVM.healthMessage, "the worst case needs the health warning on screen")
        let unsetRecorder = LayoutFrameRecorder()
        let unsetWindow = UIWindow(windowScene: scene)
        unsetWindow.rootViewController = UIHostingController(rootView: ContentView(runtime: unsetVM, onLayoutFrame: { key, frame in unsetRecorder.frames[key] = frame }))
        unsetWindow.makeKeyAndVisible()
        unsetWindow.layoutIfNeeded()
        for _ in 0..<40 where unsetRecorder.frames["bottomControls"] == nil || unsetRecorder.frames["guidanceDial"] == nil || unsetRecorder.frames["topOverlay"] == nil { try await Task.sleep(nanoseconds: 50_000_000) }
        try await Task.sleep(nanoseconds: 300_000_000)
        unsetWindow.layoutIfNeeded()
        XCTAssertEqual(unsetVM.m04Instruction, .setObjectCenter)
        let unsetDial = try XCTUnwrap(unsetRecorder.frames["guidanceDial"])
        let unsetBottom = try XCTUnwrap(unsetRecorder.frames["bottomControls"])
        let unsetTop = try XCTUnwrap(unsetRecorder.frames["topOverlay"])
        let unsetSafe = unsetWindow.bounds.inset(by: unsetWindow.safeAreaInsets)
        XCTAssertFalse(unsetTop.intersects(crosshairZone), "unset: top overlay \(unsetTop) covers the crosshair \(crosshairZone)")
        XCTAssertTrue(unsetTop.insetBy(dx: -1, dy: -1).contains(unsetDial), "unset: guidance panel \(unsetDial) is not fully visible in the top overlay \(unsetTop)")
        XCTAssertFalse(unsetBottom.intersects(crosshairZone), "unset: bottom controls \(unsetBottom) cover the crosshair \(crosshairZone)")
        XCTAssertTrue(unsetSafe.contains(unsetDial), "unset: guidance panel \(unsetDial) outside safe area \(unsetSafe)")
        XCTAssertTrue(unsetSafe.contains(unsetBottom), "unset: bottom controls \(unsetBottom) outside safe area \(unsetSafe)")
        // The hot/low-storage/low-battery warning must be on screen, not scrolled away.
        let health = try XCTUnwrap(unsetRecorder.frames["healthMessage"], "health warning was never laid out")
        XCTAssertGreaterThan(health.height, 0)
        XCTAssertTrue(unsetBottom.insetBy(dx: -1, dy: -1).contains(health), "health warning \(health) is not fully visible in the bottom band \(unsetBottom)")
        XCTAssertFalse(health.intersects(crosshairZone))
        attachSnapshot(of: unsetWindow, named: "main-screen-center-unset")
        unsetWindow.isHidden = true
        unsetWindow.rootViewController = nil
        await unsetVM.stop()

        for (name, view) in [("new-scan-wizard", AnyView(NavigationStack { NewScanWizard(onStart: { _ in }) })), ("scan-history", AnyView(NavigationStack { LocalScanHistoryView(root: root) }))] {
            let sheetWindow = UIWindow(windowScene: scene)
            sheetWindow.rootViewController = UIHostingController(rootView: view)
            sheetWindow.makeKeyAndVisible()
            try await Task.sleep(nanoseconds: 300_000_000)
            attachSnapshot(of: sheetWindow, named: name)
            sheetWindow.isHidden = true
            sheetWindow.rootViewController = nil
        }
    }

    @MainActor
    private func attachSnapshot(of window: UIWindow, named name: String) {
        let image = UIGraphicsImageRenderer(bounds: window.bounds).image { _ in _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
        let png = image.pngData() ?? Data()
        XCTAssertFalse(png.isEmpty, "snapshot \(name) is empty")
        let attachment = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
    #endif

    func testCoveragePoseMapperMeasuresAroundObjectCenter() {
        let configuration = OrbitCoverageConfiguration()
        let center = [1.0, 0.2, -2.0]
        func map(_ dx: Double, _ dy: Double, _ dz: Double) -> CoveragePoseObservation {
            CoveragePoseMapper.map(captureID: "c", pose: orbitPose(1 + dx, 0.2 + dy, -2 + dz), configuration: configuration, center: center)
        }
        XCTAssertEqual(map(0, 0.1, -0.5).sector, CoverageSector(ringID: "h10", azimuthIndex: 0))
        XCTAssertEqual(map(0.5, 0.1, 0).sector, CoverageSector(ringID: "h10", azimuthIndex: 4))
        XCTAssertEqual(map(0, 0.1, 0.5).sector, CoverageSector(ringID: "h10", azimuthIndex: 8))
        let wrap = map(-0.01, 0.2, -1)
        XCTAssertEqual(wrap.sector?.azimuthIndex, 15)
        XCTAssertGreaterThan(wrap.azimuthDegrees ?? 0, 359)
        // Half-open 10-degree bands: h10 [5, 15), h20 [15, 25), h30 [25, 35), h40 [35, 45), h50 [45, 55).
        let inside: [(Double, String)] = [(5, "h10"), (14.9, "h10"), (15, "h20"), (25, "h30"), (35, "h40"), (44.9, "h40"), (45, "h50"), (54.9, "h50")]
        for (degrees, ring) in inside {
            XCTAssertEqual(map(0, tan(degrees * Double.pi / 180), -1).sector?.ringID, ring, "\(degrees)")
        }
        for degrees in [-20.0, 0, 4.9, 55, 60] {
            XCTAssertEqual(map(0, tan(degrees * Double.pi / 180), -1).status, "elevation_out_of_range", "\(degrees)")
        }
        // The device bug: around the AR world origin the same camera lands in another wedge.
        let camera = orbitPose(1, 0.3, -1.5)
        XCTAssertEqual(CoveragePoseMapper.map(captureID: "c", pose: camera, configuration: configuration).sector, CoverageSector(ringID: "h10", azimuthIndex: 1))
        XCTAssertEqual(map(0, 0.1, 0.5).sector?.azimuthIndex, 8)
        // nil center keeps the historical mapping; a malformed center is never guessed.
        XCTAssertEqual(CoveragePoseMapper.map(captureID: "c", pose: camera, configuration: configuration), CoveragePoseMapper.map(captureID: "c", pose: camera, configuration: configuration, center: [0, 0, 0]))
        XCTAssertEqual(CoveragePoseMapper.map(captureID: "c", pose: camera, configuration: configuration, center: [1, 2]).status, "object_center_invalid")
        // Coverage and duplicate detection use the same center.
        var model = OrbitCoverageModel(configuration: configuration)
        XCTAssertEqual(model.observe(captureID: "c", poseBinding: acceptedPoseBinding(captureID: "c", pose: camera), center: center).sector, CoverageSector(ringID: "h10", azimuthIndex: 8))
        let near = orbitPose(0.99, 0.3, -1.5)
        let duplicate = NearDuplicateDetector.evaluate(candidate: DuplicateEvidence(captureID: "n", poseBinding: acceptedPoseBinding(captureID: "n", pose: near)), accepted: [DuplicateEvidence(captureID: "c", poseBinding: acceptedPoseBinding(captureID: "c", pose: camera))], configuration: configuration, center: center)
        XCTAssertTrue(duplicate.isDuplicate)
    }

    func testOrbitGuidanceInstructionsTargetsAndProtocolText() {
        let configuration = OrbitCoverageConfiguration()
        func at(_ azimuth: Double, _ elevation: Double) -> CoveragePoseObservation {
            let ring = configuration.rings.first { elevation >= $0.minimumElevation && elevation < $0.maximumElevation }
            return CoveragePoseObservation(captureID: "live", sector: ring.map { CoverageSector(ringID: $0.id, azimuthIndex: Int(azimuth / 22.5)) }, azimuthDegrees: azimuth, elevationDegrees: elevation, status: ring == nil ? "elevation_out_of_range" : "available")
        }
        func instruction(_ current: CoveragePoseObservation?, _ target: CoverageSector?, centerSet: Bool = true) -> OrbitGuidanceInstruction {
            OrbitGuidance.instruction(current: current, target: target, configuration: configuration, centerSet: centerSet)
        }
        func sector(_ ring: String, _ index: Int) -> CoverageSector { CoverageSector(ringID: ring, azimuthIndex: index) }
        XCTAssertEqual(instruction(at(100, 10), sector("h10", 4), centerSet: false), .setObjectCenter)
        XCTAssertEqual(instruction(nil, sector("h10", 4)), .waitForTracking)
        XCTAssertEqual(instruction(at(100, 10), nil), .complete)
        XCTAssertEqual(instruction(at(100, 10), sector("h10", 4)), .holdAndCapture)
        XCTAssertEqual(instruction(at(100, 10), sector("h10", 4)).text, "Hold here — tap Manual Capture")
        // Larger azimuth is to the operator's left; both directions and the 0/360 wrap.
        XCTAssertEqual(instruction(at(11.25, 10), sector("h10", 4)), .walk(.left, degrees: 90))
        XCTAssertEqual(instruction(at(191.25, 10), sector("h10", 4)), .walk(.right, degrees: 90))
        XCTAssertEqual(instruction(at(350, 10), sector("h10", 0)), .walk(.left, degrees: 20))
        XCTAssertEqual(instruction(at(10, 10), sector("h10", 15)), .walk(.right, degrees: 20))
        XCTAssertEqual(instruction(at(11.25, 10), sector("h10", 4)).text, "Walk left ~90° around the package")
        // Height before azimuth; below 5 deg (out of range) the operator is told to raise the phone.
        XCTAssertEqual(instruction(at(100, 0), sector("h10", 4)), .raise(toRingID: "h10"))
        XCTAssertEqual(instruction(at(300, 0), sector("h10", 2)).text, "Raise the phone to 10° above (side view)")
        XCTAssertEqual(instruction(at(100, 20), sector("h10", 4)), .lower(toRingID: "h10"))
        XCTAssertEqual(instruction(at(100, 60), sector("h20", 4)), .lower(toRingID: "h20"))
        XCTAssertEqual(instruction(at(100, 20), sector("h50", 4)), .raise(toRingID: "h50"))
        XCTAssertEqual(instruction(at(300, 10), sector("h50", 2)).text, "Raise the phone and look down at the package")
        XCTAssertEqual(instruction(at(300, 10), sector("h20", 2)).text, "Raise the phone to 20° above")
        XCTAssertEqual(instruction(at(300, 50), sector("h10", 2)).text, "Lower the phone to 10° above (side view)")
        XCTAssertEqual(configuration.rings.map { OrbitGuidance.heightName(ringID: $0.id) }, ["10° above (side view)", "20° above", "30° above", "40° above", "50° above (looking down)"])
        // Next target (not strict): nearest missing wedge on the current ring, then the nearest ring.
        let all = configuration.rings.flatMap { ring in (0..<16).map { sector(ring.id, $0) } }
        func snapshot(captured: [CoverageSector]) -> OrbitCoverageSnapshot {
            OrbitCoverageSnapshot(configuration: configuration, capturedSectors: captured, missingSectors: all.filter { !captured.contains($0) }, duplicateCaptureIDs: [], invalidCaptureIDs: [], observations: [])
        }
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: snapshot(captured: []), current: at(100, 10)), sector("h10", 4))
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: snapshot(captured: [sector("h10", 4)]), current: at(100, 10)), sector("h10", 3))
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: snapshot(captured: [sector("h10", 15)]), current: at(350, 10)), sector("h10", 0))
        let firstRingDone = snapshot(captured: (0..<16).map { sector("h10", $0) })
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: firstRingDone, current: at(100, 10)), sector("h20", 4))
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: snapshot(captured: []), current: nil), sector("h10", 0))
        // All five rings are required: every wedge of every ring is missing at the start,
        // and a camera below the lowest ring is sent up to it.
        var tabletop = OrbitCoverageModel()
        let empty = tabletop.snapshot()
        XCTAssertEqual(empty.missingSectors.count, 80)
        XCTAssertEqual(Set(empty.missingSectors.map(\.ringID)), ["h10", "h20", "h30", "h40", "h50"])
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: empty, current: nil), sector("h10", 0))
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: empty, current: at(100, 0))?.ringID, "h10")
        XCTAssertEqual(tabletop.observe(captureID: "flat", poseBinding: acceptedPoseBinding(captureID: "flat", pose: orbitPose(0, 0, 1))).status, "elevation_out_of_range")
        _ = tabletop.observe(captureID: "low", poseBinding: acceptedPoseBinding(captureID: "low", pose: orbitPose(0, tan(10 * Double.pi / 180), 1)))
        let lowOnly = tabletop.snapshot()
        XCTAssertEqual(lowOnly.capturedSectors, [sector("h10", 8)])
        XCTAssertEqual(lowOnly.completionFraction, 1.0 / 80, accuracy: 1e-12)
        XCTAssertFalse(lowOnly.isComplete)
        // The package must be in view: angle between the camera axis (-Z) and the object center.
        let facing = orbitPose(0, 0, 1)
        XCTAssertEqual(OrbitGuidance.viewAngleToCenter(pose: facing, center: [0, 0, 0]) ?? -1, 0, accuracy: 1e-9)
        XCTAssertEqual(OrbitGuidance.viewAngleToCenter(pose: facing, center: [1, 0, 1]) ?? -1, 90, accuracy: 1e-9)
        XCTAssertEqual(OrbitGuidance.viewAngleToCenter(pose: facing, center: [0, 0, 2]) ?? -1, 180, accuracy: 1e-9)
        XCTAssertEqual(OrbitGuidance.viewAngleToCenter(pose: facing, center: [tan(20 * Double.pi / 180), 0, 0]) ?? -1, 20, accuracy: 1e-9)
        XCTAssertNil(OrbitGuidance.viewAngleToCenter(pose: nil, center: [0, 0, 0]))
        XCTAssertEqual(OrbitGuidance.instruction(current: at(100, 10), target: sector("h10", 4), configuration: configuration, centerSet: true, viewAngle: 40), .pointAtPackage)
        XCTAssertEqual(OrbitGuidance.instruction(current: at(100, 10), target: sector("h10", 4), configuration: configuration, centerSet: true, viewAngle: 10), .holdAndCapture)
        XCTAssertEqual(OrbitGuidanceInstruction.pointAtPackage.text, "Point the camera at the package — keep it in the middle of the screen")
        // Protocol explains the method in plain words.
        let method = CaptureProtocolViewModel(preset: PackagingPresetCatalog.matteHDPE).sections.first
        XCTAssertEqual(method?.title, "How to take the photos")
        let text = method?.lines.joined(separator: " ") ?? ""
        XCTAssertTrue(text.contains("A4 mat"))
        XCTAssertTrue(text.contains("Set object center"))
        XCTAssertTrue(text.contains("Take 16 photos per height (one every 22.5°) at 5 heights, 10° apart — 80 photos."), text)
        XCTAssertTrue(text.contains("where the package touches the mat"))
        XCTAssertFalse(text.contains("table level"))
    }

    func testOrbitDialIsEgocentricAndMatchesWalkInstructions() {
        let configuration = OrbitCoverageConfiguration()
        // (a) The operator's own azimuth is drawn at the bottom; without a pose, azimuth 0 is.
        for current in [0.0, 22.5, 137, 202.5, 350] {
            let bottom = OrbitGuidance.dialUnitVector(screenAngle: OrbitGuidance.dialScreenAngle(azimuth: current, current: current))
            XCTAssertEqual(bottom.x, 0, accuracy: 1e-9)
            XCTAssertEqual(bottom.y, 1, accuracy: 1e-9)
        }
        XCTAssertEqual(OrbitGuidance.dialScreenAngle(azimuth: 0, current: nil), 180, accuracy: 1e-9)
        // (b) The target wedge is drawn on the side the instruction says to walk, incl. 0/360.
        let cases: [(current: Double, target: Int, expected: WalkDirection)] = [(22.5, 4, .left), (202.5, 4, .right), (350, 0, .left), (10, 15, .right), (100, 11, .left), (100, 0, .right)]
        for item in cases {
            let ring = configuration.rings[0]
            let observation = CoveragePoseObservation(captureID: "live", sector: CoverageSector(ringID: ring.id, azimuthIndex: Int(item.current / 22.5)), azimuthDegrees: item.current, elevationDegrees: 10, status: "available")
            let target = CoverageSector(ringID: ring.id, azimuthIndex: item.target)
            guard case .walk(let direction, _) = OrbitGuidance.instruction(current: observation, target: target, configuration: configuration, centerSet: true) else { return XCTFail("expected a walk instruction for \(item)") }
            XCTAssertEqual(direction, item.expected)
            let wedge = OrbitGuidance.dialUnitVector(screenAngle: OrbitGuidance.dialScreenAngle(azimuth: OrbitGuidance.wedgeCenter(azimuthIndex: item.target, configuration: configuration), current: item.current))
            if direction == .left { XCTAssertLessThan(wedge.x, 0, "\(item)") } else { XCTAssertGreaterThan(wedge.x, 0, "\(item)") }
        }
    }

    func testStandardPolicyNeedsEightyOverlappingPhotosAcrossFiveRings() {
        let configuration = OrbitCoverageConfiguration()
        XCTAssertEqual(configuration.azimuthBinCount, 16)
        XCTAssertEqual(configuration.rings.map(\.id), ["h10", "h20", "h30", "h40", "h50"])
        XCTAssertEqual(configuration.rings.map(\.minimumElevation), [5, 15, 25, 35, 45])
        XCTAssertEqual(configuration.rings.map(\.maximumElevation), [15, 25, 35, 45, 55])
        XCTAssertTrue(configuration.rings.allSatisfy(\.required))
        XCTAssertEqual(StandardBottleCoveragePolicy.standard.requirements.map(\.ringID), ["h10", "h20", "h30", "h40", "h50"])
        XCTAssertEqual(StandardBottleCoveragePolicy.standard.requirements.map(\.minimumSectorCount), [16, 16, 16, 16, 16])
        XCTAssertTrue(StandardBottleCoveragePolicy.standard.requirements.allSatisfy(\.required))
        // Turntable is pinned to its previous orbit configuration.
        let turntable = PackagingPresetCatalog.turntable.coverage
        XCTAssertEqual(turntable.orbit.azimuthBinCount, 24)
        XCTAssertEqual(turntable.orbit.rings.map(\.id), ["lower", "middle", "upper"])
        XCTAssertFalse(turntable.orbit.strictOrder)
        XCTAssertEqual(turntable.ringRequirements.requirements.map(\.minimumSectorCount), [4, 4, 4])
        func run(spacing: Double, elevations: [Double]) -> (snapshot: OrbitCoverageSnapshot, rings: RingCoverageEvaluation, photos: Int) {
            var model = OrbitCoverageModel(configuration: configuration)
            var photos = 0
            for elevation in elevations {
                for azimuth in stride(from: 11.25, to: 360, by: spacing) {
                    let a = azimuth * Double.pi / 180
                    let id = "e\(Int(elevation))-a\(Int(azimuth * 100))"
                    let pose = orbitPose(sin(a), tan(elevation * Double.pi / 180), -cos(a))
                    _ = model.observe(captureID: id, poseBinding: acceptedPoseBinding(captureID: id, pose: pose))
                    photos += 1
                }
            }
            let snapshot = model.snapshot()
            return (snapshot, RingCoverageEvaluation(snapshot: snapshot), photos)
        }
        // 22.5-degree spacing at five heights 10 degrees apart: 80 photos complete every ring.
        let dense = run(spacing: 22.5, elevations: [10, 20, 30, 40, 50])
        XCTAssertEqual(dense.photos, 80)
        XCTAssertEqual(dense.snapshot.capturedSectors.count, 80)
        XCTAssertTrue(dense.snapshot.isComplete)
        XCTAssertTrue(dense.rings.isComplete)
        // The old 45-degree spacing (8 per ring) leaves gaps on every ring.
        let sparse = run(spacing: 45, elevations: [10, 20, 30, 40, 50])
        XCTAssertEqual(sparse.photos, 40)
        XCTAssertFalse(sparse.snapshot.isComplete)
        XCTAssertEqual(sparse.snapshot.missingSectors.count, 40)
        XCTAssertFalse(sparse.rings.isComplete)
        XCTAssertEqual(sparse.rings.missingRingIDs, ["h10", "h20", "h30", "h40", "h50"])
        // Three heights only (the old ring layout) leave two rings empty.
        let threeHeights = run(spacing: 22.5, elevations: [10, 30, 50])
        XCTAssertEqual(threeHeights.photos, 48)
        XCTAssertFalse(threeHeights.snapshot.isComplete)
        XCTAssertEqual(threeHeights.rings.missingRingIDs, ["h20", "h40"])
    }

    func testStrictOrderFollowsRingsAndNeighbouringWedges() throws {
        let configuration = OrbitCoverageConfiguration(strictOrder: true)
        XCTAssertEqual(PackagingPresetCatalog.matteHDPE.coverage.orbit, configuration)
        XCTAssertFalse(OrbitCoverageConfiguration().strictOrder)
        let elevations: [String: Double] = ["h10": 10, "h20": 20, "h30": 30, "h40": 40, "h50": 50]
        var counter = 0
        func observe(_ model: inout OrbitCoverageModel, _ ring: String, _ index: Int) -> CoveragePoseObservation {
            counter += 1
            let a = (Double(index) + 0.5) * 22.5 * Double.pi / 180
            let id = "c\(counter)"
            return model.observe(captureID: id, poseBinding: acceptedPoseBinding(captureID: id, pose: orbitPose(sin(a), tan((elevations[ring] ?? 0) * Double.pi / 180), -cos(a))))
        }
        // In order: h10 from wedge 5 round to wedge 4 (wrap-around), then each next ring starts
        // at the wedge nearest the current azimuth. 80 photos complete the scan.
        var model = OrbitCoverageModel(configuration: configuration)
        var last: CoveragePoseObservation?
        for ring in ["h10", "h20", "h30", "h40", "h50"] {
            let start: Int
            if ring == "h10" {
                start = 5
            } else {
                let target = try XCTUnwrap(OrbitGuidance.nextTarget(snapshot: model.snapshot(), current: last))
                XCTAssertEqual(target.ringID, ring)
                XCTAssertEqual(target.azimuthIndex, last?.sector?.azimuthIndex, "next ring starts above the last photo")
                start = target.azimuthIndex
            }
            for step in 0..<16 {
                let index = (start + step) % 16
                if step > 0 { XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: model.snapshot(), current: last), CoverageSector(ringID: ring, azimuthIndex: index)) }
                let observation = observe(&model, ring, index)
                XCTAssertEqual(observation.status, "available", "\(ring) \(index)")
                last = observation
            }
        }
        let done = model.snapshot()
        XCTAssertEqual(done.capturedSectors.count, 80)
        XCTAssertTrue(done.isComplete)
        XCTAssertTrue(RingCoverageEvaluation(snapshot: done).isComplete)
        XCTAssertNil(OrbitGuidance.nextTarget(snapshot: done, current: last))
        // Skipping a wedge (or going backwards) is refused and not counted; a retake of the
        // last wedge is allowed but not counted twice.
        var skip = OrbitCoverageModel(configuration: configuration)
        XCTAssertEqual(observe(&skip, "h10", 3).status, "available")
        let skipped = observe(&skip, "h10", 5)
        XCTAssertEqual(skipped.status, "capture_out_of_order")
        XCTAssertNil(skipped.sector)
        XCTAssertEqual(observe(&skip, "h10", 2).status, "capture_out_of_order")
        XCTAssertEqual(skip.snapshot().capturedSectors, [CoverageSector(ringID: "h10", azimuthIndex: 3)])
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: skip.snapshot(), current: skipped), CoverageSector(ringID: "h10", azimuthIndex: 4))
        XCTAssertEqual(observe(&skip, "h10", 3).status, "available")
        XCTAssertEqual(skip.snapshot().capturedSectors.count, 1)
        XCTAssertEqual(observe(&skip, "h10", 4).status, "available")
        // Wrap-around inside a ring: from wedge 15 the next wedge is 0.
        var wrap = OrbitCoverageModel(configuration: configuration)
        _ = observe(&wrap, "h10", 15)
        XCTAssertEqual(OrbitGuidance.nextTarget(snapshot: wrap.snapshot(), current: nil), CoverageSector(ringID: "h10", azimuthIndex: 0))
        XCTAssertEqual(observe(&wrap, "h10", 0).status, "available")
        // Jumping to another ring early is refused, also as the very first photo.
        XCTAssertEqual(observe(&skip, "h20", 5).status, "capture_out_of_order")
        XCTAssertEqual(observe(&skip, "h50", 5).status, "capture_out_of_order")
        XCTAssertEqual(skip.snapshot().capturedSectors.count, 2)
        var early = OrbitCoverageModel(configuration: configuration)
        XCTAssertEqual(observe(&early, "h30", 0).status, "capture_out_of_order")
        XCTAssertTrue(early.snapshot().capturedSectors.isEmpty)
        XCTAssertTrue(OrbitGuidance.allowsInOrder(CoverageSector(ringID: "h10", azimuthIndex: 9), snapshot: early.snapshot()), "any wedge may start the first ring")
        XCTAssertFalse(OrbitGuidance.allowsInOrder(nil, snapshot: early.snapshot()))
        // Without strict order nothing changes.
        XCTAssertTrue(OrbitGuidance.allowsInOrder(nil, snapshot: OrbitCoverageModel().snapshot()))
        XCTAssertNil(OrbitGuidance.strictOrderStep(snapshot: OrbitCoverageModel().snapshot()))
        // Contexts persisted before strict order decode as not strict.
        let legacy = try JSONDecoder().decode(OrbitCoverageConfiguration.self, from: Data(#"{"azimuthBinCount":8,"rings":[]}"#.utf8))
        XCTAssertFalse(legacy.strictOrder)
        XCTAssertEqual(try JSONDecoder().decode(OrbitCoverageConfiguration.self, from: JSONEncoder().encode(configuration)), configuration)
    }

    @MainActor
    func testStrictOrderRuntimeTargetsNextWedgeAndDoesNotCountOutOfOrderPhotos() {
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false)
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE)
        func record(_ id: String, _ index: Int, elevation: Double = 10) -> CoveragePoseObservation {
            let a = (Double(index) + 0.5) * 22.5 * Double.pi / 180
            let pose = orbitPose(sin(a), tan(elevation * Double.pi / 180), -cos(a))
            return vm.recordAcceptedCaptureCoverage(AcceptedCaptureRecord(captureID: id, sequence: 0, sourceFilename: "\(id).heic", metadataFilename: "\(id).json", poseBinding: acceptedPoseBinding(captureID: id, pose: pose)))
        }
        XCTAssertEqual(record("a", 3).status, "available")
        XCTAssertEqual(vm.m04CoverageTarget, CoverageSector(ringID: "h10", azimuthIndex: 4))
        XCTAssertEqual(record("b", 6).status, "capture_out_of_order")
        XCTAssertEqual(record("c", 4, elevation: 30).status, "capture_out_of_order")
        XCTAssertEqual(vm.m04Coverage.capturedSectors, [CoverageSector(ringID: "h10", azimuthIndex: 3)])
        XCTAssertEqual(vm.m04CoverageTarget, CoverageSector(ringID: "h10", azimuthIndex: 4))
        XCTAssertEqual(record("d", 4).status, "available")
        XCTAssertEqual(vm.m04CoverageTarget, CoverageSector(ringID: "h10", azimuthIndex: 5))
        XCTAssertTrue(ContentView.manualBlockHint("capture_out_of_order").hasPrefix("Out of order — go back to the blue wedge"))
    }

    func testObjectCenterFromBasePlaneHitHeightAndPlausibility() {
        func hit(_ position: [Double], camera: [Double] = [0, 0.3, 0], normal: [Double] = [0, 1, 0]) -> BasePlaneHit {
            BasePlaneHit(position: position, normal: normal, cameraPosition: camera, method: "base_plane_raycast", worldIdentity: "w")
        }
        func rejection(_ result: Result<ObjectCenter, ObjectCenterRejection>) -> ObjectCenterRejection? {
            if case .failure(let reason) = result { return reason }
            return nil
        }
        let date = Date(timeIntervalSince1970: 100)
        guard case .success(let center) = ObjectCenterBuilder.center(from: hit([0.1, -0.05, -0.4]), packageHeight: 0.20, heightSource: "operator_entered", at: date) else { return XCTFail("plausible base point rejected") }
        XCTAssertEqual(center.position[0], 0.1, accuracy: 1e-12)
        XCTAssertEqual(center.position[1], 0.05, accuracy: 1e-12)
        XCTAssertEqual(center.position[2], -0.4, accuracy: 1e-12)
        XCTAssertEqual(center.basePosition, [0.1, -0.05, -0.4])
        XCTAssertEqual(center.packageHeightMeters, 0.20)
        XCTAssertEqual(center.heightSource, "operator_entered")
        XCTAssertEqual(center.method, "base_plane_raycast")
        XCTAssertEqual(center.setAt, date)
        // Plausibility: 0.1 m ... 1.5 m from the camera, level surface, real height.
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, -0.5, -2.0]), packageHeight: 0.2, heightSource: "x")), .tooFar)
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, 0.25, -0.03]), packageHeight: 0.2, heightSource: "x")), .tooNear)
        // Camera at y 0.3: a base 0.59 m below is a table; 0.61 m below is the floor plane.
        XCTAssertNil(rejection(ObjectCenterBuilder.center(from: hit([0, -0.29, -0.4]), packageHeight: 0.2, heightSource: "x")))
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, -0.31, -0.4]), packageHeight: 0.2, heightSource: "x")), .tooFarBelow)
        XCTAssertTrue(ObjectCenterRejection.tooFarBelow.message.contains("where the package touches the table"))
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, 0, -0.4], normal: [0, 0, 1]), packageHeight: 0.2, heightSource: "x")), .notHorizontal)
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, 0, -0.4], normal: [sin(20 * Double.pi / 180), cos(20 * Double.pi / 180), 0]), packageHeight: 0.2, heightSource: "x")), .notHorizontal)
        XCTAssertNil(rejection(ObjectCenterBuilder.center(from: hit([0, 0, -0.4], normal: [sin(10 * Double.pi / 180), cos(10 * Double.pi / 180), 0]), packageHeight: 0.2, heightSource: "x")))
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, 0, -0.4]), packageHeight: 0, heightSource: "x")), .invalidHeight)
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([0, 0, -0.4]), packageHeight: Double.nan, heightSource: "x")), .invalidHeight)
        XCTAssertEqual(rejection(ObjectCenterBuilder.center(from: hit([Double.nan, 0, -0.4]), packageHeight: 0.2, heightSource: "x")), .invalidHit)
        XCTAssertTrue(ObjectCenterRejection.notHorizontal.message.contains("where the package touches the table"))
        XCTAssertEqual(PackageHeightDefaults.meters(for: .bottle), 0.20)
        XCTAssertEqual(PackageHeightDefaults.meters(for: .jar), 0.12)
        XCTAssertEqual(PackageHeightDefaults.meters(for: .other), 0.15)
    }

    @MainActor
    func testARWorldChangeRestartsCoverageAndResumeKeepsPreviousWorldUncounted() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "world-change")
        try await ScanSessionStore(layout: layout).create(NewScanDraft(sessionID: "world-change", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: PackagingPresetCatalog.matteHDPE))
        func makeRuntime() -> CaptureRuntimeViewModel {
            let runtime = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false)
            runtime.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
            return runtime
        }
        let world = TestARWorld()
        let vm = makeRuntime()
        vm.bindObjectCenterSources(center: nil, worldIdentity: { world.identity })
        let centerSet = await vm.setObjectCenter(ObjectCenter(position: [0, 0, 0], method: "test_injected", worldIdentity: "world-1"))
        XCTAssertTrue(centerSet)
        let record = AcceptedCaptureRecord(captureID: "p1", sequence: 0, sourceFilename: "p1.heic", metadataFilename: "p1.json", poseBinding: acceptedPoseBinding(captureID: "p1", pose: orbitPose(0, 0.1, 0.5)))
        let observation = vm.recordAcceptedCaptureCoverage(record)
        XCTAssertEqual(observation.frameID, "world-1")
        XCTAssertEqual(vm.m04Coverage.capturedSectors, [CoverageSector(ringID: "h10", azimuthIndex: 8)])

        // Tracking reset: the center is dropped, live coverage restarts, the old wedges are kept apart.
        world.identity = "world-2"
        let refused = await vm.requestManualCapture()
        XCTAssertEqual(refused.decision.blockingReasons, ["object_center_unset"])
        XCTAssertEqual(vm.captureToast?.text, CaptureRuntimeViewModel.worldResetMessage)
        XCTAssertNil(vm.m04ObjectCenter)
        XCTAssertTrue(vm.m04Coverage.capturedSectors.isEmpty)
        XCTAssertEqual(vm.m04PreviousWorldCoverage?.capturedSectors.count, 1)
        XCTAssertTrue(vm.m04RingCoverage.statuses.allSatisfy { $0.capturedSectorCount == 0 })
        await vm.waitForM04ContextPersistence()
        let persisted = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(persisted.previousWorldCoverage?.capturedSectors.count, 1)
        XCTAssertEqual(persisted.orbitCoverage?.capturedSectors.count, 0)

        // Resume after relaunch (new AR world): restored coverage is flagged, not counted.
        var oldModel = OrbitCoverageModel(configuration: PackagingPresetCatalog.matteHDPE.coverage.orbit)
        _ = oldModel.observe(captureID: "p1", poseBinding: acceptedPoseBinding(captureID: "p1", pose: orbitPose(0, 0.1, 0.5)), center: [0, 0, 0], frameID: "world-1")
        let resumed = makeRuntime()
        resumed.bindObjectCenterSources(center: nil, worldIdentity: { "world-3" })
        XCTAssertTrue(resumed.restoreM04OrbitCoverage(oldModel.snapshot()))
        XCTAssertEqual(resumed.m04Coverage.capturedSectors.count, 1)
        resumed.restoreObjectCenter(ObjectCenter(position: [0, 0, 0], method: "test_injected", worldIdentity: "world-1"))
        XCTAssertNil(resumed.m04ObjectCenter)
        XCTAssertTrue(resumed.m04Coverage.capturedSectors.isEmpty)
        XCTAssertEqual(resumed.m04PreviousWorldCoverage?.observations.first?.frameID, "world-1")
        XCTAssertTrue(resumed.m04RingCoverage.statuses.allSatisfy { $0.capturedSectorCount == 0 })
        XCTAssertFalse(resumed.m04Completion.mandatoryMissingAreas.isEmpty)
        // Legacy coverage (no stored center, world-origin sectors) is not counted either.
        let legacy = makeRuntime()
        XCTAssertTrue(legacy.restoreM04OrbitCoverage(oldModel.snapshot()))
        legacy.restoreObjectCenter(nil)
        XCTAssertTrue(legacy.m04Coverage.capturedSectors.isEmpty)
        XCTAssertEqual(legacy.m04PreviousWorldCoverage?.capturedSectors.count, 1)
    }

    @MainActor
    func testPackageHeightIsNotInheritedBetweenScansAndResumeUsesRecordedHeight() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        func makeRuntime() -> CaptureRuntimeViewModel {
            CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false)
        }
        let matte = PackagingPresetCatalog.matteHDPE
        // Scan A (bottle): operator raises the height to 25 cm.
        let vm = makeRuntime()
        vm.beginScan(preset: matte, layout: SessionStorageLayout(root: root, sessionID: "scan-a"), packageType: .bottle)
        XCTAssertEqual(vm.packageHeightMeters, 0.20, accuracy: 1e-12)
        XCTAssertEqual(vm.packageHeightSource, "package_type_default")
        vm.adjustPackageHeight(byCentimeters: 5)
        XCTAssertEqual(vm.packageHeightMeters, 0.25, accuracy: 1e-9)
        XCTAssertEqual(vm.packageHeightSource, "operator_entered")
        // Resume scan B (jar, legacy context without a center) in the same runtime: no inheritance.
        vm.beginScan(preset: matte, layout: SessionStorageLayout(root: root, sessionID: "scan-b"), packageType: .jar)
        vm.restoreObjectCenter(nil)
        XCTAssertEqual(vm.packageHeightMeters, 0.12, accuracy: 1e-12)
        XCTAssertEqual(vm.packageHeightSource, "package_type_default")
        // A bare configure also resets (no stale operator value).
        vm.adjustPackageHeight(byCentimeters: 3)
        vm.configureM04QualityRuntime(preset: matte, layout: SessionStorageLayout(root: root, sessionID: "scan-c"))
        XCTAssertEqual(vm.packageHeightSource, "package_type_default")
        // Relaunch-resume of a bottle whose stored center has no recorded height: 20 cm default.
        let relaunched = makeRuntime()
        relaunched.bindObjectCenterSources(center: nil, worldIdentity: { "new-world" })
        relaunched.beginScan(preset: matte, layout: SessionStorageLayout(root: root, sessionID: "scan-d"), packageType: .bottle)
        relaunched.restoreObjectCenter(ObjectCenter(position: [0, 0.1, 0], method: "test_injected", worldIdentity: "old-world"))
        XCTAssertEqual(relaunched.packageHeightMeters, 0.20, accuracy: 1e-12)
        XCTAssertEqual(relaunched.packageHeightSource, "package_type_default")
        XCTAssertNil(relaunched.m04ObjectCenter)
        // ...and with a recorded operator height, that height and source are kept across worlds.
        let recorded = makeRuntime()
        recorded.bindObjectCenterSources(center: nil, worldIdentity: { "new-world" })
        recorded.beginScan(preset: matte, layout: SessionStorageLayout(root: root, sessionID: "scan-e"), packageType: .bottle)
        recorded.restoreObjectCenter(ObjectCenter(position: [0, 0.09, 0], method: "test_injected", worldIdentity: "old-world", basePosition: [0, 0, 0], packageHeightMeters: 0.18, heightSource: "operator_entered"))
        XCTAssertEqual(recorded.packageHeightMeters, 0.18, accuracy: 1e-12)
        XCTAssertEqual(recorded.packageHeightSource, "operator_entered")
        // Turntable: resume leaves restored coverage in place, as a mid-session reset does.
        let turntable = makeRuntime()
        turntable.beginScan(preset: PackagingPresetCatalog.turntable, layout: SessionStorageLayout(root: root, sessionID: "scan-t"), packageType: .bottle)
        var model = OrbitCoverageModel(configuration: PackagingPresetCatalog.turntable.coverage.orbit)
        _ = model.observe(captureID: "t1", poseBinding: acceptedPoseBinding(captureID: "t1", pose: orbitPose(0, 0, 0.5)))
        XCTAssertTrue(turntable.restoreM04OrbitCoverage(model.snapshot()))
        turntable.restoreObjectCenter(nil)
        XCTAssertEqual(turntable.m04Coverage.capturedSectors.count, 1)
        XCTAssertNil(turntable.m04PreviousWorldCoverage)
    }

    func testCaptureToastExplainsEachOutcome() {
        let allowed = ManualCaptureDecision(allowed: true, warnings: [], blockingReasons: [])
        let placed = CoveragePoseObservation(captureID: "p", sector: CoverageSector(ringID: "upper", azimuthIndex: 2), azimuthDegrees: 100, elevationDegrees: 20, status: "available")
        XCTAssertEqual(CaptureToast.text(decision: allowed, saved: true, observation: placed, newlyCovered: true, capturedCount: 5, totalCount: 24), "Saved: upper ring, wedge 3 (5/24)")
        XCTAssertEqual(CaptureToast.text(decision: allowed, saved: true, observation: placed, newlyCovered: false, capturedCount: 5, totalCount: 24), "Saved, but this wedge was already covered — go to the blue wedge")
        let unplaced = CoveragePoseObservation(captureID: "p", sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: "pose_unavailable")
        XCTAssertTrue(CaptureToast.text(decision: allowed, saved: true, observation: unplaced, newlyCovered: false, capturedCount: 0, totalCount: 24).hasPrefix("Saved, but the position is unknown (pose_unavailable)"))
        XCTAssertEqual(CaptureToast.text(decision: allowed, saved: false, observation: nil, newlyCovered: false, capturedCount: 0, totalCount: 24), "Not saved: the camera did not return a photo — try again")
        let blocked = ManualCaptureDecision(allowed: false, warnings: [], blockingReasons: ["object_center_unset"])
        XCTAssertEqual(CaptureToast.text(decision: blocked, saved: false, observation: nil, newlyCovered: false, capturedCount: 0, totalCount: 24, blockHint: "set it"), "Not saved: set it")
        XCTAssertEqual(CaptureToast.text(decision: blocked, saved: false, observation: nil, newlyCovered: false, capturedCount: 0, totalCount: 24), "Not saved: object_center_unset")
        // Turntable photos have no orbit wedges and no object center.
        XCTAssertEqual(CaptureToast.text(decision: allowed, saved: true, observation: unplaced, newlyCovered: false, capturedCount: 0, totalCount: 24, orbit: false), "Saved — record the turntable angle for this photo")
    }

    @MainActor
    func testManualCaptureRequiresObjectCenterAndDropsItWhenTheARWorldChanges() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "center-gate")
        try await ScanSessionStore(layout: layout).create(NewScanDraft(sessionID: "center-gate", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: PackagingPresetCatalog.matteHDPE))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()), automaticallyPoll: false)
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: layout)
        let frame = QualityImageFrame(width: 64, height: 48, luminance: Array(repeating: 0.5, count: 64 * 48))
        _ = await vm.analyzeM04Candidate(sessionID: "center-gate", captureID: "candidate", sequence: 0, monotonicTimestamp: ProcessInfo.processInfo.systemUptime, frame: frame)

        let unset = await vm.requestManualCapture(captureID: "refused-unset")
        XCTAssertEqual(unset.decision.blockingReasons, ["object_center_unset"])
        // The refusal is audited like coordinator decisions.
        let audit = try await QualityCandidateLogStore(layout: layout).snapshot()
        XCTAssertTrue(audit.contains { $0.captureID == "refused-unset" && $0.manualAudit?.blockingReasons == ["object_center_unset"] })
        XCTAssertEqual(vm.m04Instruction, .setObjectCenter)
        XCTAssertTrue(vm.captureToast?.text.contains("Set object center") == true)
        let noCamera = await vm.setObjectCenterFromScreenCenter()
        XCTAssertFalse(noCamera)

        let world = TestARWorld()
        vm.bindObjectCenterSources(center: { BasePlaneHit(position: [0.1, 0, -0.4], normal: [0, 1, 0], cameraPosition: [0, 0.3, 0], method: "test_raycast", worldIdentity: world.identity) }, worldIdentity: { world.identity })
        let set = await vm.setObjectCenterFromScreenCenter()
        XCTAssertTrue(set)
        XCTAssertEqual(vm.m04ObjectCenter?.method, "test_raycast")
        // Base point lifted by half the (type-default) package height; source recorded honestly.
        XCTAssertEqual(vm.m04ObjectCenter?.position[1] ?? -1, PackageHeightDefaults.meters(for: .other) / 2, accuracy: 1e-12)
        XCTAssertEqual(vm.m04ObjectCenter?.heightSource, "package_type_default")
        vm.adjustPackageHeight(byCentimeters: 5)
        XCTAssertEqual(vm.packageHeightSource, "operator_entered")
        XCTAssertEqual(vm.m04ObjectCenter?.position[1] ?? -1, 0.10, accuracy: 1e-9)
        XCTAssertEqual(vm.m04ObjectCenter?.heightSource, "operator_entered")
        await vm.waitForM04ContextPersistence()
        let stored = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(stored.objectCenter, vm.m04ObjectCenter)
        let withCenter = await vm.requestManualCapture()
        XCTAssertFalse(withCenter.decision.blockingReasons.contains("object_center_unset"))

        // A tracking reset or new session changes the AR world: the center is dropped.
        world.identity = "world-2"
        let afterReset = await vm.requestManualCapture()
        XCTAssertEqual(afterReset.decision.blockingReasons, ["object_center_unset"])
        XCTAssertNil(vm.m04ObjectCenter)
        // Resume restores a stored center only inside the same AR world.
        vm.restoreObjectCenter(stored.objectCenter)
        XCTAssertNil(vm.m04ObjectCenter)
        XCTAssertNotNil(vm.objectCenterMessage)
        world.identity = "world-1"
        vm.restoreObjectCenter(stored.objectCenter)
        XCTAssertEqual(vm.m04ObjectCenter, stored.objectCenter)
        // Contexts written before this field existed still decode.
        let legacy = try JSONDecoder().decode(M04ScanContext.self, from: JSONEncoder().encode(M04ScanContext(preset: PackagingPresetCatalog.matteHDPE)))
        XCTAssertNil(legacy.objectCenter)
    }

    #if canImport(SwiftUI) && canImport(UIKit)
    @MainActor
    func testSessionPhotoViewerListsAcceptedCapturesInSequenceOrder() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "photos")
        let session = ScanSessionStore(layout: layout)
        try await session.create(NewScanDraft(sessionID: "photos", packageName: "Bottle", packageType: .bottle, captureMode: .freehand))
        let jpeg = try XCTUnwrap(makeJPEGFixture(width: 8, height: 6))
        var accepted: [String] = []
        for (id, sequence) in [("c", 2), ("a", 0), ("b", 1)] {
            accepted.append(id)
            let record = AcceptedCaptureRecord(captureID: id, sequence: sequence, sourceFilename: "\(id).heic", metadataFilename: "\(id).json")
            try await session.storeAcceptedCapture(source: jpeg, record: record, metadata: try JSONEncoder().encode(record), state: try JSONEncoder().encode(PersistedSessionState(sessionID: "photos", nextSequence: accepted.count, epoch: 0, acceptedIDs: accepted)))
        }
        // A record outside state.acceptedIDs is not an accepted photo.
        let orphan = AcceptedCaptureRecord(captureID: "x", sequence: 9, sourceFilename: "x.heic", metadataFilename: "x.json")
        try jpeg.write(to: layout.images.appendingPathComponent("x.heic"))
        try JSONEncoder().encode(orphan).write(to: layout.photoRecords.appendingPathComponent("x.json"))
        var model = OrbitCoverageModel()
        _ = model.observe(captureID: "b", poseBinding: acceptedPoseBinding(captureID: "b", pose: orbitPose(0, 0.1, 0.5)))
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: PackagingPresetCatalog.matteHDPE, orbitCoverage: model.snapshot()))

        let items = SessionPhotoIndex.items(layout: layout)
        XCTAssertEqual(items.map(\.id), ["a", "b", "c"])
        XCTAssertEqual(items.map(\.sequence), [0, 1, 2])
        XCTAssertEqual(items.map(\.label), ["#1", "#2 · 10° wedge 9", "#3"])
        let thumbnail = try XCTUnwrap(SessionPhotoIndex.image(at: items[0].sourceURL, maxPixelSize: 300))
        XCTAssertEqual(thumbnail.width, 8)

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: NavigationStack { SessionPhotoGridView(layout: layout) })
        window.makeKeyAndVisible()
        try await Task.sleep(nanoseconds: 500_000_000)
        attachSnapshot(of: window, named: "session-photos")
        window.isHidden = true
        window.rootViewController = nil
    }
    #endif

    func testPL0111MattePresetIsVersionedConfigDrivenAndPersisted() async throws {
        let preset = PackagingPresetCatalog.preset(for: .matteHDPE)
        XCTAssertEqual(preset.id, .matteHDPE)
        XCTAssertFalse(preset.version.isEmpty)
        XCTAssertFalse(preset.lightingGuidance.isEmpty)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "preset-session")
        let store = M04SessionContextStore(layout: layout)
        try await store.persist(M04ScanContext(preset: preset))
        let loaded = try await store.load()
        XCTAssertEqual(loaded, M04ScanContext(preset: preset))
        XCTAssertEqual(PackagingPresetCatalog.preset(for: .matteHDPE).quality, preset.quality)
    }

    func testPL0112GlossyPresetTightensHighlightsAndCoverage() {
        let matte = PackagingPresetCatalog.preset(for: .matteHDPE)
        let glossy = PackagingPresetCatalog.preset(for: .glossyPET)
        XCTAssertEqual(glossy.id, .glossyPET)
        XCTAssertLessThan(glossy.quality.highlight.rejectFraction, matte.quality.highlight.rejectFraction)
        XCTAssertGreaterThanOrEqual(glossy.coverage.orbit.azimuthBinCount, matte.coverage.orbit.azimuthBinCount)
        XCTAssertTrue(glossy.lightingGuidance.contains { $0.localizedCaseInsensitiveContains("reflection") })
    }

    @MainActor
    func testPL0112GlossyPresetDrivesLiveRuntimeRepeatedBlockGuidanceAndPersistence() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "glossy")
        let store = M04SessionContextStore(layout: layout)
        try await store.persist(M04ScanContext(preset: PackagingPresetCatalog.glossyPET))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.glossyPET, layout: layout)
        XCTAssertEqual(vm.m04ActivePreset.id, .glossyPET)
        XCTAssertEqual(vm.m04ActivePreset.quality, PackagingPresetCatalog.glossyPET.quality)
        let blockedFrame = QualityImageFrame(width: 10, height: 1, luminance: [Double](repeating: 1, count: 10), objectMask: [Bool](repeating: true, count: 10))
        for sequence in 0..<3 {
            let evaluation = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "glossy", captureID: "blocked-\(sequence)", sequence: sequence, monotonicTimestamp: Double(sequence), frame: blockedFrame))
            XCTAssertEqual(evaluation.quality.metrics.highlightClipping.band, .reject)
        }
        XCTAssertEqual(vm.m04QualityGuidanceState.consecutiveHighlightBlocks, 3)
        XCTAssertTrue(vm.m04ReflectionGuidance.first?.localizedCaseInsensitiveContains("reframe") == true)
        let recoveryFrame = QualityImageFrame(width: 10, height: 1, luminance: [Double](repeating: 0.5, count: 10), objectMask: [Bool](repeating: true, count: 10))
        _ = await vm.analyzeM04Candidate(M04CandidateFrameInput(sessionID: "glossy", captureID: "recovery", sequence: 3, monotonicTimestamp: 3, frame: recoveryFrame))
        XCTAssertTrue(vm.m04ReflectionGuidance.isEmpty)
        for _ in 0..<3 { await Task.yield() }
        let loaded = try await store.load()
        XCTAssertEqual(loaded.preset.id, .glossyPET)
        XCTAssertEqual(loaded.qualityGuidance?.consecutiveHighlightBlocks, 0)
        XCTAssertEqual(loaded.qualityGuidance?.presetID, .glossyPET)
    }

    func testPL0113TransparentModeRequiresAcknowledgementWithoutFalseSuitability() {
        let preset = PackagingPresetCatalog.preset(for: .transparent)
        XCTAssertTrue(preset.requiresPreparationAcknowledgement)
        let notAcknowledged = TransparentPreparationEvaluation(acknowledged: false, treatment: .none)
        XCTAssertFalse(notAcknowledged.mayStart)
        XCTAssertEqual(notAcknowledged.suitability, "warning_only_not_physically_verified")
        let acknowledged = TransparentPreparationEvaluation(acknowledged: true, treatment: .temporaryMatte)
        XCTAssertTrue(acknowledged.mayStart)
        XCTAssertTrue(acknowledged.warningCodes.contains("transparent_reconstruction_unproven"))
        XCTAssertEqual(M04ScanContext(preset: preset, preparationAcknowledged: true, treatmentMode: TransparentTreatmentMode.temporaryMatte.rawValue).treatmentMode, "temporaryMatte")
    }

    func testPL0113TransparentTreatmentOptionsAreExplicitAndNoneIsNotTreated() async throws {
        for treatment in TransparentTreatmentMode.allCases {
            let evaluation = TransparentPreparationEvaluation(acknowledged: true, treatment: treatment)
            XCTAssertEqual(evaluation.mayStart, treatment != .none)
        }
        let preset = PackagingPresetCatalog.preset(for: .transparent)
        let blocked = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: true, environmentGuidanceAcknowledged: true, transparentTreatment: .none))
        XCTAssertFalse(blocked.canStart)
        XCTAssertTrue(blocked.issues.contains { $0.code == "transparent_treatment_required" && $0.severity == .blocker })
        let selected = try NewScanDraftValidator.make(name: "Transparent", type: .bottle, mode: .guidedOrbit, sessionID: "transparent", presetID: .transparent, preflight: ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: true, environmentGuidanceAcknowledged: true, transparentTreatment: .temporaryMatte)), treatmentMode: .temporaryMatte)
        let roundTrip = try JSONDecoder().decode(NewScanDraft.self, from: JSONEncoder().encode(selected))
        XCTAssertEqual(roundTrip.treatmentMode, .temporaryMatte)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "transparent")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset, preparationAcknowledged: true, treatmentMode: selected.treatmentMode?.rawValue, preflight: selected.preflight))
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(loaded.treatmentMode, "temporaryMatte")
    }

    func testPL0114AsymmetricCoverageRequiresHandleAndAllMajorRegions() {
        let policy = AsymmetricCoveragePolicy()
        let incomplete = AsymmetricCoverageEvaluation(observedRegions: [.front: 4, .back: 4, .left: 2, .right: 2], policy: policy)
        XCTAssertFalse(incomplete.isComplete)
        XCTAssertEqual(incomplete.missingRegions, [.handle])
        let complete = AsymmetricCoverageEvaluation(observedRegions: [.front: 1, .back: 1, .left: 1, .right: 1, .handle: 1], policy: policy)
        XCTAssertTrue(complete.isComplete)
        XCTAssertEqual(PackagingPresetCatalog.preset(for: .asymmetricJerrycan).coverage.orbit.azimuthBinCount, 16)
    }

    @MainActor
    func testPL0114AsymmetricPresetDrivesActiveGuidanceAndPersistsObservedRegions() async throws {
        let preset = PackagingPresetCatalog.preset(for: .asymmetricJerrycan)
        XCTAssertEqual(preset.coverage.asymmetricCoverage?.requiredRegions, AsymmetricCoveragePolicy().requiredRegions)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "jerrycan")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        XCTAssertTrue(vm.m04AsymmetricCoverage?.missingRegions.contains(.handle) == true)
        for region in [AsymmetricCoverageRegion.front, .back, .left, .right] {
            for _ in 0..<12 { vm.observeAsymmetricRegion(region) }
        }
        XCTAssertFalse(vm.m04AsymmetricCoverage?.isComplete == true)
        XCTAssertTrue(vm.m04Completion.mandatoryMissingAreas.contains("asymmetric_handle"))
        vm.observeAsymmetricRegion(.handle)
        XCTAssertTrue(vm.m04AsymmetricCoverage?.isComplete == true)
        XCTAssertFalse(vm.m04Completion.mandatoryMissingAreas.contains("asymmetric_handle"))
        await vm.waitForM04ContextPersistence()
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(loaded.preset.coverage.asymmetricCoverage, preset.coverage.asymmetricCoverage)
        XCTAssertEqual(loaded.asymmetricCoverage?.observedRegions[.handle], 1)
        XCTAssertTrue(loaded.asymmetricCoverage?.isComplete == true)
    }

    func testPL0115ClosurePresetUsesMainLensInvariantAndTighterFraming() {
        let preset = PackagingPresetCatalog.preset(for: .closureCap)
        XCTAssertEqual(preset.supportedLensRule, "selected_rear_main_wide_only")
        XCTAssertEqual(preset.coverage.orbit.rings.first?.id, "closure")
        XCTAssertGreaterThan(preset.quality.framing.minimumObjectFraction, PackagingPresetCatalog.preset(for: .matteHDPE).quality.framing.minimumObjectFraction)
        XCTAssertTrue(preset.preparationGuidance.contains { $0.localizedCaseInsensitiveContains("working distance") })
    }

    @MainActor
    func testPL0115ClosurePresetDrivesRuntimeFramingDetailAndRingPersistence() async throws {
        let preset = PackagingPresetCatalog.preset(for: .closureCap)
        XCTAssertEqual(preset.coverage.ringRequirements.requirements, [RingCoverageRequirement(ringID: "closure", minimumSectorCount: 8)])
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset)
        XCTAssertEqual(vm.m04ActivePreset.id, .closureCap)
        XCTAssertEqual(vm.m04RingCoverage.statuses.map(\.ringID), ["closure"])
        let quality = QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: SharpnessMetric(availability: .available, normalizedLaplacianVariance: 0.03, sampleCount: 10, band: .accept, reasonCode: "sharpness_accept"), motionBlur: MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: 0, reasons: []), highlightClipping: ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: []), shadowClipping: ClippingMetric(availability: .available, clippedFraction: 0, objectClippedFraction: 0, clippedPixelCount: 0, analyzedPixelCount: 10, band: .pass, reasons: []), framing: FramingMetric(availability: .available, objectFraction: 0.2, bounds: nil, margins: [:], band: .acceptable, reasons: []), background: BackgroundComplexityMetric(availability: .available, score: 0, luminanceVariance: 0, edgeDensity: 0, sampledPixelCount: 10, band: .clean, reasons: [])))
        let pose = acceptedPoseBinding(captureID: "closure", pose: PoseSample(timestamp: 1, transform: CoordinateTransform.translation(x: 0, y: 0.3, z: -1).values, tracking: .normal))
        let useful = DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
        let tightRejected = vm.evaluateDetailPass(passID: .closure, quality: quality, framing: FramingMetric(availability: .available, objectFraction: 0.13, bounds: nil, margins: [:], band: .acceptable, reasons: []), poseBinding: pose, duplicateDecision: useful)
        XCTAssertFalse(tightRejected.allowed)
        let accepted = vm.evaluateDetailPass(passID: .closure, quality: quality, framing: FramingMetric(availability: .available, objectFraction: 0.20, bounds: nil, margins: [:], band: .acceptable, reasons: []), poseBinding: pose, duplicateDecision: useful)
        XCTAssertTrue(accepted.allowed)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "closure")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(loaded.preset.supportedLensRule, "selected_rear_main_wide_only")
        XCTAssertEqual(loaded.preset.coverage.ringRequirements, preset.coverage.ringRequirements)
    }

    func testPL0116TurntableCoverageNormalizesAnglesAndLabelsEvidenceSource() {
        var model = TurntableCoverageModel(policy: TurntablePolicy(expectedAngleCount: 4))
        let first = model.observe(captureID: "zero", angleDegrees: 0)
        let wrap = model.observe(captureID: "wrap", angleDegrees: 360)
        XCTAssertEqual(first.source, .turntableAngle)
        XCTAssertEqual(first.sectorIndex, 0)
        XCTAssertEqual(wrap.status, "repeated_angle")
        XCTAssertEqual(model.snapshot().repeatedCaptureIDs, ["wrap"])
        XCTAssertEqual(model.snapshot().missingSectorIndices, [1, 2, 3])
        XCTAssertFalse(model.snapshot().isComplete)
    }

    @MainActor
    func testPL0116TurntableRuntimeBlocksRepeatedAnglesPersistsEvidenceAndKeepsPoseSeparate() async throws {
        struct Backend: StillPhotoBackend, Sendable {
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (Data([7, 8]), CaptureDimensions(width: 2, height: 1)) }
        }
        let orbit = OrbitCoverageConfiguration(azimuthBinCount: 2)
        let preset = PackagingPreset(id: .turntable, version: "test", displayName: "Turntable", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: orbit), lightingGuidance: [], preparationGuidance: [], requiresPreparationAcknowledgement: false)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "turntable")
        let store = ScanSessionStore(layout: layout)
        try await store.create(NewScanDraft(sessionID: "turntable", packageName: "Bottle", packageType: .bottle, captureMode: .turntable))
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset))
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        vm.configureM04QualityRuntime(preset: preset, layout: layout)
        await vm.bindStillCaptureBackend(Backend())
        XCTAssertTrue(vm.evaluateTurntableAngle(0).allowed)
        let first = vm.observeTurntableAngle(captureID: "angle-0", angleDegrees: 0)
        XCTAssertEqual(first?.source, .turntableAngle)
        XCTAssertFalse(vm.evaluateTurntableAngle(360).allowed)
        XCTAssertNil(vm.observeTurntableAngle(captureID: "repeat", angleDegrees: 360))
        let suppliedMotion = MotionCaptureBinding(captureID: "captured-angle", captureTimestamp: 0, sample: nil, delta: nil, status: "unavailable")
        let record = AcceptedCaptureRecord(captureID: "captured-angle", sequence: 0, sourceFilename: "captured-angle.heic", metadataFilename: "captured-angle.json", motionBinding: suppliedMotion)
        let state = try JSONEncoder().encode(PersistedSessionState(sessionID: "turntable", nextSequence: 1, epoch: 0, acceptedIDs: ["captured-angle"]))
        let outcome = try await vm.captureAndPersistTurntable(captureID: "captured-angle", angleDegrees: 180, record: record, metadata: Data(), state: state, store: store, poses: PoseBuffer(), motion: MotionBuffer())
        XCTAssertTrue(outcome.decision.allowed)
        XCTAssertEqual(outcome.observation?.source, .turntableAngle)
        let persisted = try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("captured-angle.json")))
        XCTAssertEqual(persisted.turntableEvidence?.source, .turntableAngle)
        XCTAssertNil(persisted.poseBinding)
        XCTAssertEqual(persisted.motionBinding, suppliedMotion)
        await vm.waitForM04ContextPersistence()
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertEqual(loaded.turntableCoverage?.capturedSectorIndices, [0, 1])
        XCTAssertTrue(loaded.turntableCoverage?.isComplete == true)
    }

    func testPL0117CaptureProtocolIsPresetDrivenAndAcknowledgementScoped() {
        for id in PackagingPresetID.allCases {
            let model = CaptureProtocolViewModel(preset: PackagingPresetCatalog.preset(for: id))
            XCTAssertFalse(model.sections.isEmpty)
            XCTAssertFalse(model.sections.flatMap { $0.lines }.isEmpty)
        }
        let transparent = PackagingPresetCatalog.preset(for: .transparent)
        var required = CaptureProtocolViewModel(preset: transparent)
        XCTAssertTrue(required.acknowledgementRequired)
        XCTAssertFalse(required.canContinue)
        required.acknowledgePreparation()
        XCTAssertTrue(required.canContinue)
        XCTAssertTrue(CaptureProtocolViewModel(preset: PackagingPresetCatalog.preset(for: .matteHDPE)).canContinue)
    }

    func testPL0117ProtocolContinueFeedsNewScanDraftAndPersistedAcknowledgement() async throws {
        let preset = PackagingPresetCatalog.preset(for: .transparent)
        var protocolModel = CaptureProtocolViewModel(preset: preset)
        XCTAssertFalse(protocolModel.canContinue)
        protocolModel.acknowledgePreparation()
        XCTAssertTrue(protocolModel.canContinue)
        let preflight = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: true, environmentGuidanceAcknowledged: true, transparentTreatment: .texturedInsert))
        var workflow = NewScanWorkflowModel()
        var draft: NewScanDraft?
        XCTAssertTrue(NewScanActionCoordinator.start(workflow: &workflow, name: "Transparent", type: .bottle, mode: .guidedOrbit, notes: "", presetID: .transparent, preflight: preflight, treatmentMode: .texturedInsert) { draft = $0 })
        XCTAssertEqual(draft?.preflight?.preparationAcknowledged, true)
        XCTAssertEqual(draft?.treatmentMode, .texturedInsert)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString); defer { try? FileManager.default.removeItem(at: root) }
        let layout = SessionStorageLayout(root: root, sessionID: "protocol")
        try await M04SessionContextStore(layout: layout).persist(M04ScanContext(preset: preset, preparationAcknowledged: draft?.preflight?.preparationAcknowledged ?? false, treatmentMode: draft?.treatmentMode?.rawValue, preflight: draft?.preflight))
        let loaded = try await M04SessionContextStore(layout: layout).load()
        XCTAssertTrue(loaded.preparationAcknowledged)
    }

    func testPL0118PreflightBlocksMissingGuidanceAndPreservesCalibrationWarning() {
        let preset = PackagingPresetCatalog.preset(for: .transparent)
        let result = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: false, environmentGuidanceAcknowledged: false))
        XCTAssertFalse(result.canStart)
        XCTAssertEqual(result.calibration, .ownerRequired)
        XCTAssertTrue(result.issues.contains { $0.code == "preparation_acknowledgement_required" && $0.severity == .blocker })
        XCTAssertTrue(result.issues.contains { $0.code == "environment_guidance_required" && $0.severity == .blocker })
        XCTAssertTrue(result.issues.contains { $0.code == "calibration_owner_required" && $0.severity == .warning })
        XCTAssertTrue(result.issues.contains { $0.code == "transparent_reconstruction_unproven" && $0.severity == .warning })
    }

    func testPL0118PreflightAllowsAdmittedSessionWithExplicitOwnerRequiredCalibration() {
        let preset = PackagingPresetCatalog.preset(for: .matteHDPE)
        let result = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertTrue(result.canStart)
        XCTAssertEqual(result.issues.map(\.code), ["calibration_owner_required", "environment_guidance_acknowledged"])
        let draft = try? NewScanDraftValidator.make(name: "Bottle", type: .bottle, mode: .guidedOrbit, sessionID: "preflight-session", presetID: .matteHDPE, preflight: result)
        XCTAssertEqual(draft?.presetID, .matteHDPE)
        XCTAssertEqual(draft?.preflight, result)
    }

    func testPL0118PreflightBlocksCameraAndStorageFailures() {
        let preset = PackagingPresetCatalog.preset(for: .matteHDPE)
        let result = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, cameraReady: false, sessionReady: true, storageAvailable: false, calibration: .provisionalTestCalibrated, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertFalse(result.canStart)
        XCTAssertTrue(result.issues.contains { $0.code == "camera_unavailable" && $0.severity == .blocker })
        XCTAssertTrue(result.issues.contains { $0.code == "storage_unavailable" && $0.severity == .blocker })
        XCTAssertTrue(result.issues.contains { $0.code == "calibration_owner_required" && $0.severity == .warning })
    }

    func testPL0118PreflightIsTableDrivenAcrossPresetsAndHealthConditions() {
        for id in PackagingPresetID.allCases {
            let treatment: TransparentTreatmentMode = id == .transparent ? .temporaryMatte : .none
            let result = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: PackagingPresetCatalog.preset(for: id), cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerVerified, preparationAcknowledged: true, environmentGuidanceAcknowledged: true, transparentTreatment: treatment))
            XCTAssertTrue(result.canStart, id.rawValue)
            XCTAssertTrue(result.issues.contains { $0.severity == .information && $0.code == "environment_guidance_acknowledged" })
            if id == .transparent { XCTAssertTrue(result.issues.contains { $0.code == "transparent_reconstruction_unproven" && $0.severity == .warning }) }
        }

        var admission = CaptureAdmissionController()
        admission.update(.warning(HealthDecision(severity: .warning, messages: ["battery_low"])))
        let warning = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: PackagingPresetCatalog.matteHDPE, admission: admission, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerVerified, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertTrue(warning.canStart)
        XCTAssertTrue(warning.issues.contains { $0.code == "health_warning" && $0.severity == .warning })

        admission.update(.hardStop(HealthDecision(severity: .hardStop, messages: ["thermal_critical", "storage_critical"])))
        let hardStop = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: PackagingPresetCatalog.matteHDPE, admission: admission, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerVerified, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertFalse(hardStop.canStart)
        XCTAssertTrue(hardStop.issues.contains { $0.code == "health_hard_stop" && $0.severity == .blocker })
    }

    @MainActor
    func testPL0118RuntimeReadinessTransitionsFeedExactPreflightEligibility() async {
        let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
        XCTAssertFalse(vm.newScanReadiness.sessionReady)
        await vm.start()
        XCTAssertTrue(vm.newScanReadiness.sessionReady)
        // Fresh install: Application Support may not exist yet; readiness must create it, not report storage_unavailable.
        XCTAssertTrue(vm.newScanReadiness.storageAvailable)
        let unavailable = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: PackagingPresetCatalog.matteHDPE, admission: vm.admission, cameraReady: vm.newScanReadiness.cameraReady, sessionReady: vm.newScanReadiness.sessionReady, storageAvailable: vm.newScanReadiness.storageAvailable, calibration: vm.newScanReadiness.calibration, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertFalse(unavailable.canStart)
        XCTAssertTrue(unavailable.issues.contains { $0.code == "camera_unavailable" && $0.severity == .blocker })
        let admitted = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: PackagingPresetCatalog.matteHDPE, cameraReady: true, sessionReady: true, storageAvailable: true, calibration: .ownerRequired, preparationAcknowledged: true, environmentGuidanceAcknowledged: true))
        XCTAssertTrue(admitted.canStart)
        await vm.stop()
        XCTAssertFalse(vm.newScanReadiness.sessionReady)
    }

    /// PL-0452: finalized scans queue only for a paired phone, and the queue survives an app
    /// restart (an interrupted send resumes as queued with the same transfer ID).
    @MainActor
    func testPL0452SyncQueueRequiresPairingAndSurvivesRestart() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let queueURL = root.appendingPathComponent("queue.json")
        let record = SessionFinalizationRecord(sessionID: "s1", state: .exported, packagePath: root.appendingPathComponent("s1.packscan").path, packageBytes: 200, packageSHA256: String(repeating: "a", count: 64))
        let unpaired = PairedSyncService(queueURL: queueURL, credential: { nil }, autoStart: false)
        XCTAssertFalse(unpaired.enqueue(record))
        XCTAssertTrue(unpaired.items.isEmpty)
        let credential = DeviceCredential(receiver: ReceiverReconnectIdentity(receiverInstanceID: "r", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "b", count: 64)), deviceID: "d", deviceSecret: "s")
        let paired = PairedSyncService(queueURL: queueURL, credential: { credential }, autoStart: false)
        XCTAssertFalse(paired.enqueue(SessionFinalizationRecord(sessionID: "s0", state: .inProgress)))
        XCTAssertTrue(paired.enqueue(record))
        let queued = try XCTUnwrap(paired.items["s1"])
        XCTAssertEqual(queued.state, .queued)
        XCTAssertEqual(queued.statusText, "Queued for PackLab")
        // Simulate an app exit mid-send, then relaunch.
        var sending = queued
        sending.state = .sending
        sending.confirmedBytes = 50
        XCTAssertEqual(sending.statusText, "Sending 25%")
        try JSONEncoder().encode([sending]).write(to: queueURL)
        let relaunched = PairedSyncService(queueURL: queueURL, credential: { credential }, autoStart: false)
        let restored = try XCTUnwrap(relaunched.items["s1"])
        XCTAssertEqual(restored.state, .queued)
        XCTAssertEqual(restored.transferID, queued.transferID)
        XCTAssertTrue(relaunched.enqueue(record))
        XCTAssertEqual(relaunched.items["s1"]?.transferID, queued.transferID)
        relaunched.markDelivered(record)
        XCTAssertEqual(relaunched.items["s1"]?.statusText, "Delivered to PackLab")
        XCTAssertEqual(PairedSyncService(queueURL: queueURL, credential: { nil }, autoStart: false).items["s1"]?.state, .delivered)
    }

    func testPL0452FailedStatusAndBackoff() {
        var item = SyncQueueItem(finalization: SessionFinalizationRecord(sessionID: "s", state: .exported, packagePath: "/x", packageBytes: 10))
        item.state = .failed
        item.reason = "PackLab not reachable"
        XCTAssertTrue(item.isPending)
        XCTAssertEqual(item.statusText, "Failed: PackLab not reachable — retrying automatically")
        item.terminal = true
        XCTAssertFalse(item.isPending)
        XCTAssertEqual(item.statusText, "Failed: PackLab not reachable")
        XCTAssertEqual([1, 2, 3, 7, 50].map { SyncQueueItem.retryDelay(afterAttempts: $0) }, [5, 10, 20, 300, 300])
    }

    /// Security review LOW-5: a session rejected as `replayed_request` because the phone clock
    /// is off is reported as clock skew (measured from the receiver's `Date` header), not as
    /// "PackLab not reachable"; a receiver clock that agrees keeps the plain server error.
    @MainActor
    func testPL0452ClockSkewIsReportedFromReceiverDateHeader() async throws {
        let receiver = ReceiverReconnectIdentity(receiverInstanceID: "r", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "b", count: 64))
        let credential = DeviceCredential(receiver: receiver, deviceID: "d", deviceSecret: "s")
        let configuration = URLSessionConfiguration.ephemeral; configuration.protocolClasses = [StubTransferURLProtocol.self]
        StubTransferURLProtocol.handler = { _ in (400, Data(#"{"error_code":"replayed_request"}"#.utf8)) }
        defer { StubTransferURLProtocol.handler = nil; StubTransferURLProtocol.headers = [:] }
        StubTransferURLProtocol.headers = ["Date": "Fri, 15 Jan 2027 08:00:00 GMT"]
        func outcome(_ now: Date) async -> URLSessionTransferError? {
            let client = URLSessionTransferClient(identity: receiver, session: URLSession(configuration: configuration))
            do { try await client.openDeviceSession(credential, now: now); return nil } catch { return error as? URLSessionTransferError }
        }
        let header = Date(timeIntervalSince1970: 1_800_000_000) // Fri, 15 Jan 2027 08:00:00 GMT
        let ahead = await outcome(header.addingTimeInterval(3600))
        XCTAssertEqual(ahead, .clockSkew(seconds: 3600))
        let behind = await outcome(header.addingTimeInterval(-600))
        XCTAssertEqual(behind, .clockSkew(seconds: -600))
        let inSync = await outcome(header.addingTimeInterval(2))
        XCTAssertEqual(inSync, .server("replayed_request"))
        StubTransferURLProtocol.headers = [:]
        let unknown = await outcome(Date())
        XCTAssertEqual(unknown, .clockSkew(seconds: nil))
        XCTAssertEqual(PairedSyncService.clockSkewReason(3600), "phone clock is 60 min ahead of PackLab — set Settings > General > Date & Time to Set Automatically")
        XCTAssertEqual(PairedSyncService.clockSkewReason(-600), "phone clock is 10 min behind PackLab — set Settings > General > Date & Time to Set Automatically")
        XCTAssertEqual(PairedSyncService.clockSkewReason(nil), "phone clock is off — set Settings > General > Date & Time to Set Automatically")
    }

    /// PL-0429: a remote request reaches the capture path only when the operator allowed it,
    /// a scan is active and the request is fresh and new; otherwise it is refused unexecuted.
    @MainActor
    func testPL0429RemoteCommandGatesOnThePhone() async throws {
        let controller = RemoteCaptureController(credential: { nil })
        XCTAssertFalse(controller.enabled, "remote capture is off by default")
        // @MainActor closures are Sendable: shared test state lives in a main-actor box.
        let box = RemoteTestBox()
        controller.scan = { box.snapshot }
        controller.perform = { command in
            box.performed.append(command.commandID)
            return RemoteCommandResult(commandID: command.commandID, action: command.action, outcome: .refused, reasons: ["object_not_in_view", "Not A Code"], message: "point the camera at the package")
        }
        let capture = RemoteCommand(commandID: String(repeating: "a", count: 32), action: .capture, expiresInMs: 9000)
        let disabled = await controller.handle(capture)
        XCTAssertEqual(disabled.reasons, ["remote_control_disabled"])
        controller.enabled = true
        // Launch reset: a fresh controller (next app launch) starts off again, nothing persisted.
        XCTAssertFalse(RemoteCaptureController(credential: { nil }).enabled)
        let noScan = await controller.handle(capture)
        XCTAssertEqual(noScan.reasons, ["no_active_scan"])
        box.snapshot = RemoteScanSnapshot(scanName: "Bottle", coverageCaptured: 2, coverageTotal: 16, instruction: "Hold here — tap Manual Capture")
        let expired = await controller.handle(RemoteCommand(commandID: String(repeating: "b", count: 32), action: .capture, expiresInMs: 0))
        XCTAssertEqual(expired.reasons, ["command_expired"])
        let refused = await controller.handle(capture)
        XCTAssertEqual(refused.outcome, .refused)
        XCTAssertEqual(refused.reasons, ["object_not_in_view"], "only receiver-safe reason codes are sent")
        XCTAssertEqual(refused.summary, "PackLab remote capture refused: point the camera at the package")
        let replayed = await controller.handle(capture)
        XCTAssertEqual(replayed.reasons, ["replayed_command"])
        XCTAssertEqual(box.performed, [capture.commandID], "only one request ever reached the capture path")
        XCTAssertEqual(controller.lastResult, replayed)
        XCTAssertEqual(controller.currentStatus.coverageCaptured, 2)
        XCTAssertTrue(controller.currentStatus.scanActive && controller.currentStatus.controlEnabled)
    }

    /// PL-0429: the status body matches the receiver's strict snake_case contract and bounds.
    func testPL0429StatusWireIsBoundedSnakeCase() throws {
        let long = String(repeating: "é", count: 400)
        let result = RemoteCommandResult(commandID: String(repeating: "c", count: 32), action: .finish, outcome: .finished, reasons: Array(repeating: "ok", count: 12), message: long)
        let status = RemoteControlStatus(controlEnabled: true, scan: RemoteScanSnapshot(scanName: long, coverageCaptured: 5000, coverageTotal: 16, instruction: long), lastResult: result)
        let data = try JSONEncoder().encode(status)
        XCTAssertLessThanOrEqual(data.count, 4096)
        let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(Set(object.keys), ["scan_active", "control_enabled", "scan_name", "coverage_captured", "coverage_total", "instruction", "last_result"])
        XCTAssertEqual((object["scan_name"] as? String)?.unicodeScalars.count, 128)
        XCTAssertEqual((object["instruction"] as? String)?.unicodeScalars.count, 256)
        XCTAssertEqual(object["coverage_captured"] as? Int, 1000)
        let last = try XCTUnwrap(object["last_result"] as? [String: Any])
        XCTAssertEqual(Set(last.keys), ["command_id", "action", "outcome", "reasons", "message"])
        XCTAssertEqual((last["reasons"] as? [String])?.count, 8)
        XCTAssertEqual(last["outcome"] as? String, "finished")
        let idle = try JSONSerialization.jsonObject(with: JSONEncoder().encode(RemoteControlStatus(controlEnabled: false, scan: nil, lastResult: nil))) as? [String: Any]
        XCTAssertEqual(idle?["scan_active"] as? Bool, false)
        XCTAssertNil(idle?["last_result"], "no result is omitted, which the receiver accepts")
    }

    /// PL-0429: the long-poll returns nil on 204, decodes a command, refuses an unknown action,
    /// and both control calls carry the device session token.
    func testPL0429LongPollAndStatusTransport() async throws {
        let receiver = ReceiverReconnectIdentity(receiverInstanceID: "r", host: "127.0.0.1", port: 8443, tlsCertificateFingerprint: String(repeating: "b", count: 64))
        let configuration = URLSessionConfiguration.ephemeral; configuration.protocolClasses = [StubTransferURLProtocol.self]
        defer { StubTransferURLProtocol.handler = nil }
        let client = URLSessionTransferClient(identity: receiver, sessionToken: "tok", session: URLSession(configuration: configuration))
        StubTransferURLProtocol.handler = { request in
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer tok")
            XCTAssertEqual(request.url?.path, "/v1/control/next")
            XCTAssertEqual(request.httpMethod, "GET")
            return (204, Data())
        }
        let none = try await client.nextRemoteCommand()
        XCTAssertNil(none)
        StubTransferURLProtocol.handler = { _ in (200, Data(#"{"action":"capture","command_id":"0123456789abcdef0123456789abcdef","expires_in_ms":9990,"message":"remote_command"}"#.utf8)) }
        let command = try await client.nextRemoteCommand()
        XCTAssertEqual(command, RemoteCommand(commandID: "0123456789abcdef0123456789abcdef", action: .capture, expiresInMs: 9990))
        StubTransferURLProtocol.handler = { _ in (200, Data(#"{"action":"format_disk","command_id":"0123456789abcdef0123456789abcdef","expires_in_ms":9990}"#.utf8)) }
        do { _ = try await client.nextRemoteCommand(); XCTFail("unknown action must not decode") } catch is DecodingError {}
        StubTransferURLProtocol.handler = { request in
            XCTAssertEqual(request.url?.path, "/v1/control/status")
            XCTAssertEqual(request.httpMethod, "POST")
            XCTAssertEqual(request.value(forHTTPHeaderField: "Authorization"), "Bearer tok")
            return (400, Data(#"{"error_code":"device_revoked"}"#.utf8))
        }
        do { try await client.postRemoteStatus(RemoteControlStatus(controlEnabled: true, scan: nil, lastResult: nil)); XCTFail("revoked must throw") } catch let error as URLSessionTransferError {
            XCTAssertEqual(error, .server("device_revoked"))
        }
    }

    // MARK: PL-0535 station mode

    private static let stationShotID = "station-shot:" + String(repeating: "a", count: 64)

    /// PL-0535: a command without `station` decodes exactly as the PL-0429 request; a station
    /// command carries its fields; a malformed station value is flagged instead of failing
    /// the long-poll decode; the encoded command omits `station` when there is none.
    func testPL0535RemoteCommandDecodesOldAndStationWire() throws {
        let old = try JSONDecoder().decode(RemoteCommand.self, from: Data(#"{"action":"capture","command_id":"0123456789abcdef0123456789abcdef","expires_in_ms":9990,"message":"remote_command"}"#.utf8))
        XCTAssertEqual(old, RemoteCommand(commandID: "0123456789abcdef0123456789abcdef", action: .capture, expiresInMs: 9990))
        XCTAssertNil(old.station); XCTAssertFalse(old.stationMalformed); XCTAssertTrue(old.stationFieldsAreUsable)
        let oldWire = try XCTUnwrap(try JSONSerialization.jsonObject(with: JSONEncoder().encode(old)) as? [String: Any])
        XCTAssertEqual(Set(oldWire.keys), ["command_id", "action", "expires_in_ms"])

        let wire = #"{"action":"capture","command_id":"0123456789abcdef0123456789abcdef","expires_in_ms":9990,"message":"remote_command","station":{"shot_id":"\#(Self.stationShotID)","ring_index":2,"stop_index":15,"platter_deg":337.5,"top_down":false}}"#
        let station = try JSONDecoder().decode(RemoteCommand.self, from: Data(wire.utf8))
        XCTAssertEqual(station.station, RemoteStationShot(shotID: Self.stationShotID, ringIndex: 2, stopIndex: 15, platterDegrees: 337.5, topDown: false))
        XCTAssertTrue(station.stationFieldsAreUsable)
        let roundTrip = try JSONDecoder().decode(RemoteCommand.self, from: JSONEncoder().encode(station))
        XCTAssertEqual(roundTrip, station)

        let malformed = try JSONDecoder().decode(RemoteCommand.self, from: Data(#"{"action":"capture","command_id":"0123456789abcdef0123456789abcdef","expires_in_ms":9990,"station":"ring 2"}"#.utf8))
        XCTAssertTrue(malformed.stationMalformed); XCTAssertNil(malformed.station); XCTAssertFalse(malformed.stationFieldsAreUsable)
        for bad in [RemoteStationShot(shotID: "Bad Shot", ringIndex: 0, stopIndex: 0, platterDegrees: 0, topDown: false),
                    RemoteStationShot(shotID: Self.stationShotID, ringIndex: 65, stopIndex: 0, platterDegrees: 0, topDown: false),
                    RemoteStationShot(shotID: Self.stationShotID, ringIndex: 0, stopIndex: 1024, platterDegrees: 0, topDown: false),
                    RemoteStationShot(shotID: Self.stationShotID, ringIndex: 0, stopIndex: 0, platterDegrees: 360, topDown: false),
                    RemoteStationShot(shotID: Self.stationShotID, ringIndex: 0, stopIndex: 0, platterDegrees: .nan, topDown: false),
                    RemoteStationShot(shotID: String(repeating: "s", count: 97), ringIndex: 0, stopIndex: 0, platterDegrees: 0, topDown: false)] {
            XCTAssertFalse(bad.isValid, "\(bad)")
            XCTAssertFalse(RemoteCommand(commandID: "c", action: .capture, expiresInMs: 1, station: bad).stationFieldsAreUsable)
        }
        let good = RemoteStationShot(shotID: Self.stationShotID, ringIndex: 5, stopIndex: 0, platterDegrees: 0, topDown: true)
        XCTAssertTrue(good.isValid)
        XCTAssertFalse(RemoteCommand(commandID: "c", action: .finish, expiresInMs: 1, station: good).stationFieldsAreUsable, "station fields go with capture only")
    }

    /// PL-0535: only a station command's result carries `shot_id` (and, when captured,
    /// `photo_id`); every other result keeps the PL-0429 five keys.
    func testPL0535ResultEchoesShotOnlyForStationCommands() throws {
        let shot = RemoteStationShot(shotID: Self.stationShotID, ringIndex: 1, stopIndex: 3, platterDegrees: 67.5, topDown: false)
        let captured = RemoteCommandResult(commandID: String(repeating: "a", count: 32), action: .capture, outcome: .captured, message: "photo accepted", photoID: "5F2C0E1A-0000-4000-8000-000000000001")
        let plain = captured.answering(RemoteCommand(commandID: captured.commandID, action: .capture, expiresInMs: 1))
        let plainKeys = try XCTUnwrap(try JSONSerialization.jsonObject(with: JSONEncoder().encode(plain)) as? [String: Any])
        XCTAssertEqual(Set(plainKeys.keys), ["command_id", "action", "outcome", "reasons", "message"])
        let answered = captured.answering(RemoteCommand(commandID: captured.commandID, action: .capture, expiresInMs: 1, station: shot))
        let keys = try XCTUnwrap(try JSONSerialization.jsonObject(with: JSONEncoder().encode(answered)) as? [String: Any])
        XCTAssertEqual(keys["shot_id"] as? String, Self.stationShotID)
        XCTAssertEqual(keys["photo_id"] as? String, "5F2C0E1A-0000-4000-8000-000000000001")
        let refused = RemoteCommandResult(commandID: captured.commandID, action: .capture, outcome: .refused, reasons: ["station_sharpness_reject"], photoID: "X1").answering(RemoteCommand(commandID: captured.commandID, action: .capture, expiresInMs: 1, station: shot))
        XCTAssertEqual(refused.shotID, Self.stationShotID); XCTAssertNil(refused.photoID, "no photo id without a photo")
        XCTAssertNil(RemoteCommandResult(commandID: "c", action: .capture, outcome: .captured, photoID: "../etc").photoID)
        XCTAssertNil(RemoteCommandResult(commandID: "c", action: .capture, outcome: .captured, shotID: "Not A Shot").shotID)
    }

    /// PL-0535: the phone refuses unusable station fields before the capture path and hands
    /// valid ones to it; results are answered with the shot id.
    @MainActor
    func testPL0535ControllerGatesStationFields() async throws {
        let controller = RemoteCaptureController(credential: { nil })
        let box = RemoteTestBox()
        box.snapshot = RemoteScanSnapshot(scanName: "Bottle", coverageCaptured: 0, coverageTotal: 16, instruction: "")
        controller.scan = { box.snapshot }
        @MainActor final class Stations { var seen: [RemoteStationShot?] = [] }
        let stations = Stations()
        controller.perform = { command in
            box.performed.append(command.commandID)
            stations.seen.append(command.station)
            return RemoteCommandResult(commandID: command.commandID, action: command.action, outcome: .captured, message: "photo accepted", photoID: "PHOTO-1")
        }
        controller.enabled = true
        let malformed = try JSONDecoder().decode(RemoteCommand.self, from: Data(#"{"action":"capture","command_id":"\#(String(repeating: "1", count: 32))","expires_in_ms":9000,"station":{"shot_id":7}}"#.utf8))
        let refused = await controller.handle(malformed)
        XCTAssertEqual(refused.reasons, ["station_fields_invalid"]); XCTAssertNil(refused.shotID)
        let shot = RemoteStationShot(shotID: Self.stationShotID, ringIndex: 0, stopIndex: 4, platterDegrees: 90, topDown: false)
        let onFinish = await controller.handle(RemoteCommand(commandID: String(repeating: "2", count: 32), action: .finish, expiresInMs: 9000, station: shot))
        XCTAssertEqual(onFinish.reasons, ["station_fields_invalid"])
        XCTAssertTrue(box.performed.isEmpty, "unusable station fields never reach the capture path")
        let accepted = await controller.handle(RemoteCommand(commandID: String(repeating: "3", count: 32), action: .capture, expiresInMs: 9000, station: shot))
        XCTAssertEqual(accepted.outcome, .captured)
        XCTAssertEqual(accepted.shotID, Self.stationShotID); XCTAssertEqual(accepted.photoID, "PHOTO-1")
        XCTAssertEqual(controller.currentStatus.lastResult, accepted)
        let plain = await controller.handle(RemoteCommand(commandID: String(repeating: "4", count: 32), action: .capture, expiresInMs: 9000))
        XCTAssertNil(plain.shotID); XCTAssertNil(plain.photoID, "a PL-0429 command gets the PL-0429 result")
        XCTAssertEqual(stations.seen, [shot, nil])
    }

    /// PL-0535: station mode is entered only by a station command or the operator setting;
    /// it turns the AR coverage gate off, asks for the camera lock exactly once (after the
    /// first accepted shot) and blocks on the station sharpness band.
    func testPL0535StationModeGating() {
        var mode = StationCaptureMode()
        XCTAssertFalse(mode.enter(stationCommand: false, operatorSetting: false), "a plain command or tap never enters it")
        XCTAssertFalse(mode.isActive); XCTAssertTrue(mode.appliesARCoverageGate)
        XCTAssertEqual(mode.sharpnessThresholds, .provisional)
        XCTAssertFalse(mode.recordAcceptedShot()); XCTAssertNil(mode.record(shot: nil, sharpness: nil))
        XCTAssertEqual(mode.blockingReasons(sharpness: SharpnessAnalyzer.analyze(normalizedLaplacianVariance: 0, sampleCount: 1)), [])

        XCTAssertTrue(mode.enter(stationCommand: true, operatorSetting: false))
        XCTAssertEqual(mode.entry, .stationCommand); XCTAssertFalse(mode.appliesARCoverageGate)
        XCTAssertFalse(mode.enter(stationCommand: true, operatorSetting: true), "already on: not announced twice")
        mode.operatorSettingChanged(false)
        XCTAssertEqual(mode.entry, .stationCommand, "the setting cannot end a mode a station command started")
        XCTAssertEqual(mode.sharpnessThresholds, StationSharpnessPolicy.thresholds)
        XCTAssertTrue(mode.recordAcceptedShot(), "lock after the first accepted shot")
        mode.recordCameraLock(.failed)
        XCTAssertTrue(mode.recordAcceptedShot(), "a failed lock is tried again after the next accepted shot")
        mode.recordCameraLock(.lockApplied)
        XCTAssertFalse(mode.recordAcceptedShot()); XCTAssertEqual(mode.acceptedShots, 3)
        let shot = RemoteStationShot(shotID: Self.stationShotID, ringIndex: 0, stopIndex: 1, platterDegrees: 22.5, topDown: false)
        XCTAssertEqual(mode.record(shot: shot, sharpness: 0.02), StationShotRecord(shot: shot, entry: .stationCommand, cameraLock: .lockApplied, sharpness: 0.02))
        XCTAssertEqual(mode.blockingReasons(sharpness: SharpnessAnalyzer.analyze(normalizedLaplacianVariance: 0.003, sampleCount: 1, thresholds: mode.sharpnessThresholds)), ["station_sharpness_reject"])
        XCTAssertEqual(mode.blockingReasons(sharpness: SharpnessAnalyzer.analyze(normalizedLaplacianVariance: 0.005, sampleCount: 1, thresholds: mode.sharpnessThresholds)), [], "warn band is a warning, not a block")
        XCTAssertEqual(mode.blockingReasons(sharpness: SharpnessAnalyzer.analyze(.unavailable)), ["sharpness_unavailable"])
        mode.end()
        XCTAssertEqual(mode, StationCaptureMode())

        mode.operatorSettingChanged(true)
        XCTAssertEqual(mode.entry, .operatorSetting)
        mode.operatorSettingChanged(false)
        XCTAssertFalse(mode.isActive)
    }

    /// PL-0535 / PL-0481 F1: the station bands come from the calibration harness with
    /// placeholder labels; they are recorded as provisional and uncalibrated, never as an
    /// owner/device calibration.
    func testPL0535StationSharpnessThresholdsAreProvisionalAndUncalibrated() {
        XCTAssertEqual(StationSharpnessPolicy.calibration.calibrationStatus, "provisional_test_calibrated")
        XCTAssertNotEqual(StationSharpnessPolicy.calibration.calibrationStatus, "owner_device_labelled")
        XCTAssertEqual(StationSharpnessPolicy.thresholdStatus, "provisional_uncalibrated_pl0481_f1")
        XCTAssertEqual(StationSharpnessPolicy.thresholds, SharpnessThresholds(acceptMinimum: 0.012, warnMinimum: 0.004))
        XCTAssertLessThan(StationSharpnessPolicy.thresholds.acceptMinimum, SharpnessThresholds.provisional.acceptMinimum)
        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: 0.013, sampleCount: 1, thresholds: StationSharpnessPolicy.thresholds).band, .accept)
        XCTAssertEqual(SharpnessAnalyzer.analyze(normalizedLaplacianVariance: 0.013, sampleCount: 1).band, .warn)
        XCTAssertEqual(StationShotRecord(shot: nil, entry: .operatorSetting, cameraLock: .notRequested).sharpnessThresholdStatus, StationSharpnessPolicy.thresholdStatus)
    }

    /// PL-0535: the station lock is the AVFoundation focus + exposure lock on the selected
    /// device; a focus that has not settled leaves it `failed`, not silently locked.
    @MainActor
    func testPL0535StationLockUsesAVFoundationFocusAndExposureLock() {
        let lens = CameraLensIdentity(identifier: "selected", position: .back, kind: .wideAngle)
        let driver = FakeCameraDeviceControlDriver(uniqueID: "selected")
        let composition = AVFoundationCameraControlComposition(driver: driver, selectedLens: lens)
        composition.configureFocus(); composition.configureExposure(bias: 0)
        XCTAssertEqual(driver.focusMode, .continuousAutoFocus); XCTAssertEqual(driver.exposureMode, .continuousAutoExposure)
        XCTAssertEqual(composition.lockForStation(), .lockApplied)
        XCTAssertEqual(driver.focusMode, .locked); XCTAssertEqual(driver.exposureMode, .locked)
        XCTAssertEqual(driver.configurationDepth, 0, "every device configuration lock is released")

        let busy = FakeCameraDeviceControlDriver(uniqueID: "selected")
        busy.isAdjustingFocus = true
        let unsettled = AVFoundationCameraControlComposition(driver: busy, selectedLens: lens)
        XCTAssertEqual(unsettled.lockForStation(), .failed)
        XCTAssertNotEqual(busy.focusMode, .locked)
        XCTAssertNotEqual(busy.exposureMode, .locked, "no half lock: exposure stays on auto when focus fails")

        let noExposureLock = FakeCameraDeviceControlDriver(uniqueID: "selected")
        noExposureLock.supportsLockedExposure = false
        let half = AVFoundationCameraControlComposition(driver: noExposureLock, selectedLens: lens)
        half.configureFocus(); half.configureExposure(bias: 0)
        XCTAssertEqual(half.lockForStation(), .failed)
        XCTAssertEqual(noExposureLock.focusMode, .continuousAutoFocus, "focus goes back to auto when exposure cannot lock")
    }

    /// PL-0535 end to end on the view model (no AR world, no object center): a station
    /// command puts the scan in station mode and its shot is stored with the photo; a
    /// blurred frame is refused by the station sharpness gate; a plain tap without the
    /// setting stays in the hand-held flow; an old record without `stationShot` decodes.
    @MainActor
    func testPL0535StationCaptureStoresShotWithoutARCoverageGate() async throws {
        struct Backend: TimestampedStillPhotoBackend, Sendable {
            let bytes: Data
            func requestOriginalStill() async throws -> (bytes: Data, dimensions: CaptureDimensions) { (bytes, CaptureDimensions(width: 8, height: 6)) }
            func lastCaptureMonotonicTimestamp() async -> TimeInterval? { 20.0 }
        }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        func makeScan(_ id: String) async throws -> (CaptureRuntimeViewModel, SessionStorageLayout) {
            let vm = CaptureRuntimeViewModel(trackingService: FoundationARTrackingService(isAvailable: false), motionService: FoundationMotionService(), healthMonitor: DeviceHealthMonitor(provider: UnavailableDeviceHealthProvider()))
            let draft = NewScanDraft(sessionID: id, packageName: "Bottle", packageType: .bottle, captureMode: .freehand, presetID: .turntable)
            let layout = SessionStorageLayout(root: root, sessionID: id)
            try await ScanSessionStore(layout: layout).create(draft)
            vm.configureM04QualityRuntime(preset: PackagingPresetCatalog.turntable, layout: layout)
            await vm.bindStillCaptureBackend(Backend(bytes: try XCTUnwrap(makeJPEGFixture(width: 8, height: 6))))
            return (vm, layout)
        }
        func feed(_ vm: CaptureRuntimeViewModel, sharp: Bool, at timestamp: TimeInterval = 19.9) async throws {
            let buffer = try XCTUnwrap(makeLumaPixelBuffer(width: 128, height: 96, format: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange) { x, y in sharp ? ((x / 8 + y / 8) % 2 == 0 ? 60 : 190) : 128 })
            let frame = LiveQualityFrameSampler.qualityFrame(from: buffer)
            vm.bindLiveCandidateSources(frame: { (frame: frame, timestamp: timestamp) }, poses: { PoseBuffer() })
            let evaluation = await vm.analyzeLiveCandidateFrame()
            XCTAssertNotNil(evaluation)
        }
        let (vm, layout) = try await makeScan("station-a")
        XCTAssertFalse(vm.stationMode.isActive, "a new scan is never in station mode by itself")
        let shot = RemoteStationShot(shotID: Self.stationShotID, ringIndex: 1, stopIndex: 4, platterDegrees: 90, topDown: false)

        try await feed(vm, sharp: false)
        let blurred = await vm.requestManualCapture(captureID: "station-blurred", monotonicTimestamp: 20.0, station: shot)
        XCTAssertEqual(blurred.decision.blockingReasons, ["station_sharpness_reject"])
        XCTAssertEqual(vm.stationMode.entry, .stationCommand, "the station command entered (and announced) station mode")
        XCTAssertEqual(vm.stationMode.acceptedShots, 0)

        // A preview frame 1 s old (fine for a hand-held tap) is too old on the station.
        try await feed(vm, sharp: true, at: 19.0)
        let stale = await vm.requestManualCapture(captureID: "station-stale", monotonicTimestamp: 20.0, station: shot)
        XCTAssertEqual(stale.decision.blockingReasons, ["live_frame_stale"])

        try await feed(vm, sharp: true)
        let first = await vm.requestManualCapture(captureID: "station-1", monotonicTimestamp: 20.0, station: shot)
        XCTAssertTrue(first.decision.allowed, "\(first.decision.blockingReasons)")
        XCTAssertNotNil(first.still, "no AR pose and no object center are needed on the station")
        XCTAssertEqual(vm.stationMode.cameraLock, .unavailable, "no ARKit camera device in the test: the lock is recorded as unavailable")
        let second = await vm.requestManualCapture(captureID: "station-2", monotonicTimestamp: 20.0, station: RemoteStationShot(shotID: Self.stationShotID, ringIndex: 1, stopIndex: 5, platterDegrees: 112.5, topDown: false))
        XCTAssertNotNil(second.still)
        let records = try ["station-1", "station-2"].map { try JSONDecoder().decode(AcceptedCaptureRecord.self, from: Data(contentsOf: layout.photoRecords.appendingPathComponent("\($0).json"))) }
        XCTAssertEqual(records[0].stationShot?.shot, shot)
        XCTAssertEqual(records[0].stationShot?.entry, .stationCommand)
        XCTAssertEqual(records[0].stationShot?.cameraLock, .notRequested, "the first photo is taken before the lock")
        XCTAssertEqual(records[1].stationShot?.cameraLock, .unavailable)
        XCTAssertEqual(records[1].stationShot?.shot?.stopIndex, 5)
        XCTAssertEqual(records[0].stationShot?.sharpnessThresholdStatus, "provisional_uncalibrated_pl0481_f1")
        XCTAssertGreaterThan(try XCTUnwrap(records[0].stationShot?.sharpness), StationSharpnessPolicy.thresholds.acceptMinimum)
        XCTAssertEqual(records[0].stationShot?.sharpnessFrameTimestamp, 19.9)
        let encoded = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(contentsOf: layout.photoRecords.appendingPathComponent("station-1.json"))) as? [String: Any])
        let stored = try XCTUnwrap((encoded["stationShot"] as? [String: Any])?["shot"] as? [String: Any])
        XCTAssertEqual(stored["shot_id"] as? String, Self.stationShotID); XCTAssertEqual(stored["platter_deg"] as? Double, 90)
        vm.endActiveSession(sessionID: "station-a")
        XCTAssertFalse(vm.stationMode.isActive, "station mode ends with the scan")

        // Hand-held scan, no setting: a plain tap keeps the AR coverage gate.
        let (handheld, _) = try await makeScan("handheld-b")
        handheld.configureM04QualityRuntime(preset: PackagingPresetCatalog.matteHDPE, layout: SessionStorageLayout(root: root, sessionID: "handheld-b"))
        try await feed(handheld, sharp: true)
        let tap = await handheld.requestManualCapture(captureID: "tap-1", monotonicTimestamp: 20.0)
        XCTAssertTrue(tap.decision.blockingReasons.contains("object_center_unset"), "\(tap.decision.blockingReasons)")
        XCTAssertFalse(handheld.stationMode.isActive)
        // The explicit setting is the other way in.
        handheld.setStationModeSetting(true)
        XCTAssertEqual(handheld.stationMode.entry, .operatorSetting)
        let settingTap = await handheld.requestManualCapture(captureID: "tap-2", monotonicTimestamp: 20.0)
        XCTAssertNotNil(settingTap.still, "\(settingTap.decision.blockingReasons)")
        handheld.setStationModeSetting(false)
        XCTAssertFalse(handheld.stationMode.isActive)

        // Records written before PL-0535 decode with no station fields.
        let old = AcceptedCaptureRecord(captureID: "old", sequence: 0, sourceFilename: "old.heic", metadataFilename: "old.json")
        var legacy = try XCTUnwrap(try JSONSerialization.jsonObject(with: JSONEncoder().encode(old)) as? [String: Any])
        XCTAssertNil(legacy["stationShot"]); legacy.removeValue(forKey: "stationShot")
        XCTAssertNil(try JSONDecoder().decode(AcceptedCaptureRecord.self, from: JSONSerialization.data(withJSONObject: legacy)).stationShot)
    }

}

#endif

// Static verification on Windows covers target wiring, source membership, and privacy settings.
// xcodebuild execution on simulator/macOS CI is intentionally deferred to the authorized M16 runner.

/// PL-0430: AR preview packages produced by `packlab_core.ar_preview` (golden below is a
/// synthetic tetrahedron canonicalised by that module; tests/core/test_ar_preview.py
/// re-checks this literal's digest from Python).
final class ARPreviewPackageTests: XCTestCase {
    static let golden = #"{"authority":{"class":"AR_VISUAL_REFERENCE_ONLY","mold_use_authorized":false,"on_device_scale_verified":false,"physical_accuracy_validation_status":"DEFERRED_OWNER_VALIDATION","scan_master_replaced":false},"content_sha256":"d01e251a87afaff78ecf6d3460d5a02f1c4ba503dad278015711671b0e05073d","contract":"packlab.ar-preview-mesh.v1","display_scale_basis":"MM_UNVERIFIED_TO_METRES_DISPLAY_ONLY","frame":"REALITYKIT_Y_UP_METRES_ORIGIN_BASE_CENTRE","indices":[0,2,1,0,1,3,1,2,3,2,0,3],"positions":[-0.05,0.0,0.05,0.05,0.0,0.05,0.0,0.0,-0.05,0.0,0.1,0.0],"source":{"brep_revision_id":"cad-brep:synthetic","cad_preview_revision_id":"cad-preview:synthetic","coordinate_unit":"mm_unverified","design_model_revision_id":"design-model:synthetic-tetra","parent_kind":"STANDALONE_DESIGN_GEOMETRY","scale_state":"metric-unverified"}}"#

    func testPL0430GoldenPackageParsesWithVerifiedDigestAndVisualOnlyAuthority() throws {
        let package = try ARPreviewPackage.parse(Data(Self.golden.utf8))
        XCTAssertEqual(package.contentSHA256, "d01e251a87afaff78ecf6d3460d5a02f1c4ba503dad278015711671b0e05073d")
        XCTAssertEqual(package.designModelRevisionID, "design-model:synthetic-tetra")
        XCTAssertEqual(package.positions.count, 4)
        XCTAssertEqual(package.indices.count, 12)
        XCTAssertEqual(package.positions[3], SIMD3<Float>(0.0, 0.1, 0.0))
        XCTAssertTrue(package.authorityBanner.hasPrefix("AR VISUAL REFERENCE ONLY"))
        XCTAssertFalse(ARPreviewFeatureFlag.isEnabled(UserDefaults(suiteName: UUID().uuidString)!))
    }

    func testPL0430TamperedBytesAreRejectedByTheDigest() {
        let tampered = Self.golden.replacingOccurrences(of: "0.1,0.0]", with: "0.2,0.0]")
        XCTAssertThrowsError(try ARPreviewPackage.parse(Data(tampered.utf8))) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .digestMismatch)
        }
        XCTAssertThrowsError(try ARPreviewPackage.parse(Data())) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .tooLarge)
        }
    }

    func testPL0430FrameScaleBasisContractAndBoundsAreEnforced() throws {
        func resealed(_ body: String) -> Data {
            let withoutDigest = body.replacingOccurrences(
                of: #""content_sha256":"d01e251a87afaff78ecf6d3460d5a02f1c4ba503dad278015711671b0e05073d","#,
                with: ""
            )
            let digest = SourceIntegrity.digest(Data(withoutDigest.utf8))
            return Data(withoutDigest.replacingOccurrences(
                of: #"},"contract""#, with: #"},"content_sha256":"\#(digest)","contract""#
            ).utf8)
        }
        let cases: [(String, String, ARPreviewPackageError)] = [
            ("REALITYKIT_Y_UP_METRES_ORIGIN_BASE_CENTRE", "OTHER_FRAME", .malformed),
            ("MM_UNVERIFIED_TO_METRES_DISPLAY_ONLY", "ANY TEXT FOR THE BANNER", .malformed),
            (#""contract":"packlab.ar-preview-mesh.v1""#, #""contract":"packlab.ar-preview-mesh.v2""#, .unsupportedContract),
            ("0.0,0.1,0.0]", "0.0,10.5,0.0]", .geometryInvalid),
        ]
        for (old, new, expected) in cases {
            XCTAssertThrowsError(try ARPreviewPackage.parse(resealed(Self.golden.replacingOccurrences(of: old, with: new)))) { error in
                XCTAssertEqual(error as? ARPreviewPackageError, expected, new)
            }
        }
        XCTAssertThrowsError(try ARPreviewPackage.parse(Data(count: ARPreviewPackage.maximumBytes + 1))) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .tooLarge)
        }
    }

    func testPL0430AuthorityUpgradeAndBadGeometryFailClosedEvenWithAValidDigest() throws {
        func resealed(_ body: String) -> Data {
            let withoutDigest = body.replacingOccurrences(
                of: #""content_sha256":"d01e251a87afaff78ecf6d3460d5a02f1c4ba503dad278015711671b0e05073d","#,
                with: ""
            )
            let digest = SourceIntegrity.digest(Data(withoutDigest.utf8))
            return Data(withoutDigest.replacingOccurrences(
                of: #"},"contract""#, with: #"},"content_sha256":"\#(digest)","contract""#
            ).utf8)
        }
        XCTAssertNoThrow(try ARPreviewPackage.parse(resealed(Self.golden)))
        let upgraded = Self.golden.replacingOccurrences(of: #""mold_use_authorized":false"#, with: #""mold_use_authorized":true"#)
        XCTAssertThrowsError(try ARPreviewPackage.parse(resealed(upgraded))) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .authorityInvalid)
        }
        let outOfRange = Self.golden.replacingOccurrences(of: "[0,2,1,", with: "[0,2,9,")
        XCTAssertThrowsError(try ARPreviewPackage.parse(resealed(outOfRange))) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .geometryInvalid)
        }
        for (old, new) in [
            (#""scan_master_replaced":false"#, #""scan_master_replaced":true"#),
            (#""on_device_scale_verified":false"#, #""on_device_scale_verified":true"#),
            (#""class":"AR_VISUAL_REFERENCE_ONLY""#, #""class":"SCAN_MASTER""#),
            (#""DEFERRED_OWNER_VALIDATION""#, #""VALIDATED""#),
        ] {
            XCTAssertThrowsError(try ARPreviewPackage.parse(resealed(Self.golden.replacingOccurrences(of: old, with: new)))) { error in
                XCTAssertEqual(error as? ARPreviewPackageError, .authorityInvalid)
            }
        }
        let degenerate = Self.golden.replacingOccurrences(of: "[0,2,1,", with: "[0,0,1,")
        XCTAssertThrowsError(try ARPreviewPackage.parse(resealed(degenerate))) { error in
            XCTAssertEqual(error as? ARPreviewPackageError, .geometryInvalid)
        }
    }
}
