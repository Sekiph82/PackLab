import Foundation
#if canImport(SwiftUI)
import SwiftUI
#endif

/// The quality engine consumes normalized luminance samples produced by the
/// camera adapter.  Keeping this value type independent of UIKit/Core Image
/// makes the production seam deterministic and keeps the algorithm testable on
/// the Windows builder.  Luminance values are expected in the closed interval
/// [0, 1]; invalid samples make the frame unavailable rather than being
/// silently clamped into evidence.
public struct QualityImageFrame: Sendable, Equatable {
    public let width: Int
    public let height: Int
    public let luminance: [Double]
    public let objectMask: [Bool]?

    public init(width: Int, height: Int, luminance: [Double], objectMask: [Bool]? = nil) {
        self.width = width
        self.height = height
        self.luminance = luminance
        self.objectMask = objectMask
    }

    public var isAvailable: Bool {
        width > 0 && height > 0 && luminance.count == width * height && luminance.allSatisfy { $0.isFinite && (0...1).contains($0) } && (objectMask == nil || objectMask?.count == luminance.count)
    }

    public var objectMaskIsUsable: Bool {
        isAvailable && objectMask?.contains(true) == true
    }

    public static let unavailable = QualityImageFrame(width: 0, height: 0, luminance: [])
}

#if canImport(CoreVideo)
import CoreVideo

/// Live-candidate adapter: reduces the luma (Y) plane of a bi-planar 4:2:0 camera
/// buffer (420f full range or 420v video range, as delivered by ARFrame.capturedImage)
/// to a small QualityImageFrame with luminance normalized to [0, 1]. Each output cell is
/// the mean of a 4x4 grid of samples inside that cell. No object mask is produced:
/// framing/background stay "unavailable" rather than being inferred.
public enum LiveQualityFrameSampler {
    public static func qualityFrame(from buffer: CVPixelBuffer, width: Int = 64, height: Int = 48) -> QualityImageFrame {
        let format = CVPixelBufferGetPixelFormatType(buffer)
        let fullRange = format == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
        guard fullRange || format == kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, width > 0, height > 0 else { return .unavailable }
        guard CVPixelBufferLockBaseAddress(buffer, .readOnly) == kCVReturnSuccess else { return .unavailable }
        defer { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
        let planeWidth = CVPixelBufferGetWidthOfPlane(buffer, 0)
        let planeHeight = CVPixelBufferGetHeightOfPlane(buffer, 0)
        let rowBytes = CVPixelBufferGetBytesPerRowOfPlane(buffer, 0)
        guard planeWidth >= width, planeHeight >= height, let base = CVPixelBufferGetBaseAddressOfPlane(buffer, 0) else { return .unavailable }
        let luma = base.assumingMemoryBound(to: UInt8.self)
        // ponytail: 16 samples per cell keeps this ~50k reads per frame; a full box filter
        // (or vImage downscale) is the upgrade if sub-sampling aliasing skews sharpness.
        let samples = 4
        var values: [Double] = []
        values.reserveCapacity(width * height)
        for cellY in 0..<height {
            let y0 = cellY * planeHeight / height, y1 = (cellY + 1) * planeHeight / height
            for cellX in 0..<width {
                let x0 = cellX * planeWidth / width, x1 = (cellX + 1) * planeWidth / width
                var sum = 0
                for sy in 0..<samples {
                    let y = y0 + (2 * sy + 1) * (y1 - y0) / (2 * samples)
                    for sx in 0..<samples {
                        let x = x0 + (2 * sx + 1) * (x1 - x0) / (2 * samples)
                        sum += Int(luma[y * rowBytes + x])
                    }
                }
                let mean = Double(sum) / Double(samples * samples)
                values.append(fullRange ? mean / 255 : min(1, max(0, (mean - 16) / 219)))
            }
        }
        return QualityImageFrame(width: width, height: height, luminance: values)
    }
}
#endif

public enum QualityMetricAvailability: String, Codable, Sendable, Equatable {
    case available
    case unavailable
    case stale
    case invalid
}

public enum SharpnessBand: String, Codable, Sendable, Equatable {
    case accept
    case warn
    case reject
    case unavailable
}

/// Sharpness units are normalized Laplacian variance over a fixed 48x48 grid.
/// The fixed analysis grid prevents a larger still from receiving a larger
/// score solely because it contains more pixels.  Values are provisional until
/// owner/device-labelled captures are supplied through the calibration harness.
public struct SharpnessThresholds: Codable, Sendable, Equatable {
    public let acceptMinimum: Double
    public let warnMinimum: Double
    public init(acceptMinimum: Double = 0.018, warnMinimum: Double = 0.006) {
        self.acceptMinimum = max(0, acceptMinimum)
        self.warnMinimum = max(0, min(warnMinimum, self.acceptMinimum))
    }
    public static let provisional = SharpnessThresholds()
}

public struct SharpnessMetric: Codable, Sendable, Equatable {
    public let availability: QualityMetricAvailability
    public let normalizedLaplacianVariance: Double?
    public let sampleCount: Int
    public let band: SharpnessBand
    public let reasonCode: String
    public init(availability: QualityMetricAvailability, normalizedLaplacianVariance: Double?, sampleCount: Int, band: SharpnessBand, reasonCode: String) {
        self.availability = availability
        self.normalizedLaplacianVariance = normalizedLaplacianVariance
        self.sampleCount = sampleCount
        self.band = band
        self.reasonCode = reasonCode
    }
}

public enum SharpnessAnalyzer {
    public static let analysisSide = 48

    public static func analyze(_ frame: QualityImageFrame, thresholds: SharpnessThresholds = .provisional) -> SharpnessMetric {
        guard frame.isAvailable else {
            return SharpnessMetric(availability: .unavailable, normalizedLaplacianVariance: nil, sampleCount: 0, band: .unavailable, reasonCode: "sharpness_unavailable")
        }
        let grid = normalizedGrid(frame, side: analysisSide)
        guard grid.count >= 9 else {
            return SharpnessMetric(availability: .invalid, normalizedLaplacianVariance: nil, sampleCount: grid.count, band: .unavailable, reasonCode: "sharpness_grid_invalid")
        }
        var responses: [Double] = []
        responses.reserveCapacity((analysisSide - 2) * (analysisSide - 2))
        for y in 1..<(analysisSide - 1) {
            for x in 1..<(analysisSide - 1) {
                let center = grid[y * analysisSide + x]
                let neighbours = grid[(y - 1) * analysisSide + x] + grid[(y + 1) * analysisSide + x] + grid[y * analysisSide + x - 1] + grid[y * analysisSide + x + 1]
                responses.append((4 * center - neighbours) / 4)
            }
        }
        let mean = responses.reduce(0, +) / Double(responses.count)
        let variance = responses.reduce(0) { $0 + ($1 - mean) * ($1 - mean) } / Double(responses.count)
        return analyze(normalizedLaplacianVariance: variance, sampleCount: responses.count, thresholds: thresholds)
    }

    /// Classifies a measured metric through the same production threshold
    /// seam used by frame analysis.  The injectable metric form keeps exact
    /// threshold behavior testable without pretending that synthetic pixels
    /// are an owner/device calibration capture.
    public static func analyze(normalizedLaplacianVariance: Double, sampleCount: Int, thresholds: SharpnessThresholds = .provisional) -> SharpnessMetric {
        guard normalizedLaplacianVariance.isFinite, sampleCount > 0 else {
            return SharpnessMetric(availability: .invalid, normalizedLaplacianVariance: nil, sampleCount: max(0, sampleCount), band: .unavailable, reasonCode: "sharpness_metric_invalid")
        }
        let band: SharpnessBand = normalizedLaplacianVariance >= thresholds.acceptMinimum ? .accept : (normalizedLaplacianVariance >= thresholds.warnMinimum ? .warn : .reject)
        return SharpnessMetric(availability: .available, normalizedLaplacianVariance: normalizedLaplacianVariance, sampleCount: sampleCount, band: band, reasonCode: "sharpness_\(band.rawValue)")
    }

    private static func normalizedGrid(_ frame: QualityImageFrame, side: Int) -> [Double] {
        (0..<side).flatMap { y in
            (0..<side).map { x in
                let sourceX = min(frame.width - 1, Int((Double(x) + 0.5) * Double(frame.width) / Double(side)))
                let sourceY = min(frame.height - 1, Int((Double(y) + 0.5) * Double(frame.height) / Double(side)))
                return frame.luminance[sourceY * frame.width + sourceX]
            }
        }
    }
}

public enum SharpnessCalibrationLabel: String, Codable, Sendable, Equatable { case sharp, usable, blurred }

public struct SharpnessCalibrationSample: Codable, Sendable, Equatable {
    public let label: SharpnessCalibrationLabel
    public let metric: Double
    public init(label: SharpnessCalibrationLabel, metric: Double) { self.label = label; self.metric = metric }
}

public struct SharpnessCalibrationResult: Codable, Sendable, Equatable {
    public let thresholds: SharpnessThresholds
    public let sampleCount: Int
    public let calibrationStatus: String
    public init(thresholds: SharpnessThresholds, sampleCount: Int, calibrationStatus: String) { self.thresholds = thresholds; self.sampleCount = sampleCount; self.calibrationStatus = calibrationStatus }
}

/// Fixture/label harness. It suggests thresholds from labelled samples but
/// never changes the metric contract and explicitly records its provisional
/// status when samples are synthetic or not owner/device verified.
public enum SharpnessCalibrationHarness {
    public static func suggestThresholds(from samples: [SharpnessCalibrationSample], ownerDeviceVerified: Bool = false) -> SharpnessCalibrationResult {
        let finite = samples.filter { $0.metric.isFinite }
        let sharp = finite.filter { $0.label == .sharp }.map(\.metric).min()
        let usable = finite.filter { $0.label == .usable }.map(\.metric).min()
        let blurred = finite.filter { $0.label == .blurred }.map(\.metric).max()
        let accept = max(0, sharp ?? usable ?? SharpnessThresholds.provisional.acceptMinimum)
        let warn = max(0, min(accept, blurred ?? usable ?? SharpnessThresholds.provisional.warnMinimum))
        return SharpnessCalibrationResult(thresholds: SharpnessThresholds(acceptMinimum: accept, warnMinimum: warn), sampleCount: finite.count, calibrationStatus: ownerDeviceVerified ? "owner_device_labelled" : "provisional_test_calibrated")
    }
}

// MARK: - PL-0535 station (turntable) capture mode

/// Sharpness bands for a phone fixed on the capture station.
///
/// PROVISIONAL AND UNCALIBRATED (PL-0481 F1): the three labelled values below are placeholders
/// chosen for the code path, not owner- or device-measured captures. Reasoning only: on the
/// station the whole product and part of the platter stay in frame at every ring, so the
/// product covers fewer cells of the fixed 48x48 analysis grid than in a hand-held close-up
/// and the same focus scores lower; with no hand shake the remaining blur causes are focus
/// and a platter that has not settled. Replace them with `SharpnessCalibrationHarness` output
/// from labelled photos taken on the real rig (PL-0533) with `ownerDeviceVerified: true`.
public enum StationSharpnessPolicy {
    public static let placeholderSamples: [SharpnessCalibrationSample] = [
        SharpnessCalibrationSample(label: .blurred, metric: 0.004),
        SharpnessCalibrationSample(label: .usable, metric: 0.008),
        SharpnessCalibrationSample(label: .sharp, metric: 0.012)
    ]
    public static let calibration = SharpnessCalibrationHarness.suggestThresholds(from: placeholderSamples, ownerDeviceVerified: false)
    public static var thresholds: SharpnessThresholds { calibration.thresholds }
    /// Recorded with every station photo so no one reads these bands as measured.
    public static let thresholdStatus = "provisional_uncalibrated_pl0481_f1"
}

/// How the station mode was entered. There is no third way: a plain command or a tap never
/// switches it on.
public enum StationModeEntry: String, Codable, Sendable, Equatable { case stationCommand = "station_command", operatorSetting = "operator_setting" }

/// Focus/exposure lock on the station: none until the first accepted shot. `lockApplied`
/// means AVFoundation accepted the focus and exposure lock on the device ARKit drives; it is
/// the applied state, not read back from the device (whether ARKit keeps it is unverified on
/// a phone). `failed`: focus did not lock, so neither did exposure (both stay on auto) and the
/// lock is tried again after the next accepted shot. `unavailable`: no controllable device.
public enum StationCameraLockState: String, Codable, Sendable, Equatable { case notRequested = "not_requested", lockApplied = "lock_applied", failed, unavailable }

/// Stored with each photo taken in station mode (accepted record, `stationShot`).
public struct StationShotRecord: Codable, Sendable, Equatable {
    /// Studio's fields for this shot; nil for a tap in station mode entered by the setting.
    public let shot: RemoteStationShot?
    public let entry: StationModeEntry
    /// The lock state when this photo was taken (the first photo is always on auto).
    public let cameraLock: StationCameraLockState
    public let sharpnessThresholdStatus: String
    /// Sharpness of the live preview frame the gate judged (taken after the request arrived,
    /// at most `StationCaptureMode.maximumFrameAge` before it was judged), not of the still.
    public let sharpness: Double?
    /// Uptime timestamp of that preview frame.
    public let sharpnessFrameTimestamp: Double?
    public init(shot: RemoteStationShot?, entry: StationModeEntry, cameraLock: StationCameraLockState, sharpnessThresholdStatus: String = StationSharpnessPolicy.thresholdStatus, sharpness: Double? = nil, sharpnessFrameTimestamp: Double? = nil) { self.shot = shot; self.entry = entry; self.cameraLock = cameraLock; self.sharpnessThresholdStatus = sharpnessThresholdStatus; self.sharpness = sharpness; self.sharpnessFrameTimestamp = sharpnessFrameTimestamp }
}

/// PL-0535 station mode: the phone is fixed and the product turns, so the ARKit coverage
/// gate (object center, view angle, strict-order wedge, AR pose evidence) does not apply,
/// focus and exposure lock after the first accepted shot, and a remote shot is refused when
/// the station sharpness band rejects it (there is no operator to override a blurred photo).
public struct StationCaptureMode: Sendable, Equatable {
    public private(set) var entry: StationModeEntry?
    public private(set) var acceptedShots = 0
    public private(set) var cameraLock: StationCameraLockState = .notRequested
    public init() {}
    public var isActive: Bool { entry != nil }
    /// A station shot is judged on a preview frame at most this old (seconds); the platter has
    /// just stopped, so the hand-held 2 s allowance could judge a frame taken mid-turn.
    public static let maximumFrameAge: TimeInterval = 0.5

    /// Enters on a station command or with the operator's setting on; returns true only when
    /// this call switched it on (the caller announces it on screen).
    @discardableResult
    public mutating func enter(stationCommand: Bool, operatorSetting: Bool) -> Bool {
        guard entry == nil else { return false }
        if stationCommand { entry = .stationCommand } else if operatorSetting { entry = .operatorSetting }
        return entry != nil
    }

    /// Switching the setting off ends a mode it started; a station-command mode ends with the scan.
    public mutating func operatorSettingChanged(_ on: Bool) {
        if on { enter(stationCommand: false, operatorSetting: true) } else if entry == .operatorSetting { self = StationCaptureMode() }
    }

    public mutating func end() { self = StationCaptureMode() }

    public var appliesARCoverageGate: Bool { !isActive }
    public var sharpnessThresholds: SharpnessThresholds { isActive ? StationSharpnessPolicy.thresholds : .provisional }

    /// Blocking reasons for a station shot from the live frame's sharpness.
    public func blockingReasons(sharpness: SharpnessMetric) -> [String] {
        guard isActive else { return [] }
        switch sharpness.band {
        case .reject: return ["station_sharpness_reject"]
        case .unavailable: return ["sharpness_unavailable"]
        case .accept, .warn: return []
        }
    }

    /// Counts an accepted station photo; true when the camera should lock now: after the
    /// first accepted shot, and again after a later one while the lock has failed.
    public mutating func recordAcceptedShot() -> Bool {
        guard isActive else { return false }
        acceptedShots += 1
        return cameraLock == .failed || (acceptedShots == 1 && cameraLock == .notRequested)
    }

    public mutating func recordCameraLock(_ state: StationCameraLockState) { if isActive { cameraLock = state } }

    public func record(shot: RemoteStationShot?, sharpness: Double?, frameTimestamp: Double? = nil) -> StationShotRecord? {
        entry.map { StationShotRecord(shot: shot, entry: $0, cameraLock: cameraLock, sharpness: sharpness, sharpnessFrameTimestamp: frameTimestamp) }
    }
}

public enum MotionBlurRisk: String, Codable, Sendable, Equatable {
    case none
    case warning
    case highRisk = "high_risk"
    case unavailable
}

public struct MotionBlurThresholds: Codable, Sendable, Equatable {
    public let warningRotationRate: Double
    public let highRotationRate: Double
    public init(warningRotationRate: Double = 0.35, highRotationRate: Double = 1.2) {
        self.warningRotationRate = max(0, warningRotationRate)
        self.highRotationRate = max(self.warningRotationRate, highRotationRate)
    }
    public static let provisional = MotionBlurThresholds()
}

public struct MotionBlurAssessment: Codable, Sendable, Equatable {
    public let risk: MotionBlurRisk
    public let availability: QualityMetricAvailability
    public let rotationRateMagnitude: Double?
    public let reasons: [String]
    public init(risk: MotionBlurRisk, availability: QualityMetricAvailability, rotationRateMagnitude: Double?, reasons: [String]) {
        self.risk = risk
        self.availability = availability
        self.rotationRateMagnitude = rotationRateMagnitude
        self.reasons = reasons
    }
}

/// Motion blur is an explainable warning layer, not a second capture gate.
/// The input binding is the M03 timestamp-domain binding; no wall-clock value
/// is compared with a CoreMotion timestamp here.
public enum MotionBlurAnalyzer {
    public static func analyze(sharpness: SharpnessMetric, motion: MotionCaptureBinding?, thresholds: MotionBlurThresholds = .provisional) -> MotionBlurAssessment {
        let imageBlurred = sharpness.band == .reject
        guard let motion else {
            return MotionBlurAssessment(risk: imageBlurred ? .warning : .unavailable, availability: .unavailable, rotationRateMagnitude: nil, reasons: imageBlurred ? ["image_blur_motion_unavailable"] : ["motion_unavailable"])
        }
        guard motion.status == "available", let sample = motion.sample, sample.isValid else {
            return MotionBlurAssessment(risk: imageBlurred ? .warning : .unavailable, availability: motion.status == "stale" ? .stale : .unavailable, rotationRateMagnitude: nil, reasons: imageBlurred ? ["image_blur_motion_stale"] : ["motion_\(motion.status)"])
        }
        let magnitude = sqrt(sample.rotationRate.reduce(0) { $0 + $1 * $1 })
        if imageBlurred && magnitude >= thresholds.highRotationRate {
            return MotionBlurAssessment(risk: .highRisk, availability: .available, rotationRateMagnitude: magnitude, reasons: ["combined_blur_and_high_motion"])
        }
        if imageBlurred {
            return MotionBlurAssessment(risk: .warning, availability: .available, rotationRateMagnitude: magnitude, reasons: [magnitude <= thresholds.warningRotationRate ? "image_blur_low_motion" : "image_blur_with_motion"])
        }
        if magnitude >= thresholds.highRotationRate {
            return MotionBlurAssessment(risk: .warning, availability: .available, rotationRateMagnitude: magnitude, reasons: ["high_motion_sharp_frame"])
        }
        return MotionBlurAssessment(risk: .none, availability: .available, rotationRateMagnitude: magnitude, reasons: [])
    }
}

public enum ClippingBand: String, Codable, Sendable, Equatable { case pass, warn, reject, unavailable }

public struct ClippingThresholds: Codable, Sendable, Equatable {
    public let luminanceCutoff: Double
    public let toleratedFraction: Double
    public let warningFraction: Double
    public let rejectFraction: Double
    public init(luminanceCutoff: Double, toleratedFraction: Double = 0.01, warningFraction: Double = 0.05, rejectFraction: Double = 0.20) {
        self.luminanceCutoff = min(1, max(0, luminanceCutoff))
        self.toleratedFraction = min(1, max(0, toleratedFraction))
        self.warningFraction = min(1, max(self.toleratedFraction, warningFraction))
        self.rejectFraction = min(1, max(self.warningFraction, rejectFraction))
    }
    public static let highlightProvisional = ClippingThresholds(luminanceCutoff: 0.98, toleratedFraction: 0.01, warningFraction: 0.05, rejectFraction: 0.20)
    public static let shadowProvisional = ClippingThresholds(luminanceCutoff: 0.05, toleratedFraction: 0.01, warningFraction: 0.08, rejectFraction: 0.25)
}

public struct ClippingMetric: Codable, Sendable, Equatable {
    public let availability: QualityMetricAvailability
    public let clippedFraction: Double?
    public let objectClippedFraction: Double?
    public let clippedPixelCount: Int
    public let analyzedPixelCount: Int
    public let band: ClippingBand
    public let reasons: [String]
    public init(availability: QualityMetricAvailability, clippedFraction: Double?, objectClippedFraction: Double?, clippedPixelCount: Int, analyzedPixelCount: Int, band: ClippingBand, reasons: [String]) {
        self.availability = availability
        self.clippedFraction = clippedFraction
        self.objectClippedFraction = objectClippedFraction
        self.clippedPixelCount = clippedPixelCount
        self.analyzedPixelCount = analyzedPixelCount
        self.band = band
        self.reasons = reasons
    }
}

public enum LuminanceClippingAnalyzer {
    /// Highlight and shadow measurements share one explicit fraction policy:
    /// tolerated fractions pass within tolerance, the configured warning
    /// fraction starts a warning, and the reject fraction is hard failure.
    public static func highlight(_ frame: QualityImageFrame, thresholds: ClippingThresholds = .highlightProvisional) -> ClippingMetric {
        analyze(frame, thresholds: thresholds, predicate: { $0 >= thresholds.luminanceCutoff }, reasonPrefix: "highlight")
    }

    public static func shadow(_ frame: QualityImageFrame, thresholds: ClippingThresholds = .shadowProvisional) -> ClippingMetric {
        analyze(frame, thresholds: thresholds, predicate: { $0 <= thresholds.luminanceCutoff }, reasonPrefix: "shadow")
    }

    private static func analyze(_ frame: QualityImageFrame, thresholds: ClippingThresholds, predicate: (Double) -> Bool, reasonPrefix: String) -> ClippingMetric {
        guard frame.isAvailable, !frame.luminance.isEmpty else {
            return ClippingMetric(availability: .unavailable, clippedFraction: nil, objectClippedFraction: nil, clippedPixelCount: 0, analyzedPixelCount: 0, band: .unavailable, reasons: ["\(reasonPrefix)_clipping_unavailable"])
        }
        let clipped = frame.luminance.map(predicate)
        let allCount = clipped.count
        let allClipped = clipped.filter { $0 }.count
        let overall = Double(allClipped) / Double(allCount)
        var selectedFraction: Double = overall
        var objectFraction: Double?
        var reasons: [String] = []
        if let mask = frame.objectMask, mask.count == clipped.count, mask.contains(true) {
            let objectIndices = clipped.indices.filter { mask[$0] }
            let objectClipped = objectIndices.filter { clipped[$0] }.count
            objectFraction = Double(objectClipped) / Double(objectIndices.count)
            selectedFraction = objectFraction ?? overall
        } else {
            reasons.append("\(reasonPrefix)_object_region_unavailable")
        }
        let band: ClippingBand
        if selectedFraction >= thresholds.rejectFraction {
            band = .reject
        } else if selectedFraction >= thresholds.warningFraction {
            band = .warn
        } else {
            band = .pass
            reasons.append(selectedFraction > thresholds.toleratedFraction ? "\(reasonPrefix)_clipping_within_warning_threshold" : "\(reasonPrefix)_clipping_within_tolerance")
        }
        reasons.append("\(reasonPrefix)_clipping_\(band.rawValue)")
        return ClippingMetric(availability: .available, clippedFraction: overall, objectClippedFraction: objectFraction, clippedPixelCount: allClipped, analyzedPixelCount: allCount, band: band, reasons: reasons)
    }
}

public struct NormalizedBounds: Codable, Sendable, Equatable {
    public let minX: Double
    public let minY: Double
    public let maxX: Double
    public let maxY: Double
    public init(minX: Double, minY: Double, maxX: Double, maxY: Double) { self.minX = minX; self.minY = minY; self.maxX = maxX; self.maxY = maxY }
    public var width: Double { max(0, maxX - minX) }
    public var height: Double { max(0, maxY - minY) }
    public var area: Double { width * height }
}

public enum FramingBand: String, Codable, Sendable, Equatable { case tooSmall = "too_small", acceptable, cropped, unavailable }

public struct FramingThresholds: Codable, Sendable, Equatable {
    public let minimumObjectFraction: Double
    public let maximumObjectFraction: Double
    public let minimumMargin: Double
    public init(minimumObjectFraction: Double = 0.08, maximumObjectFraction: Double = 0.82, minimumMargin: Double = 0.03) {
        self.minimumObjectFraction = max(0, min(1, minimumObjectFraction))
        self.maximumObjectFraction = max(self.minimumObjectFraction, min(1, maximumObjectFraction))
        self.minimumMargin = max(0, min(0.5, minimumMargin))
    }
    public static let provisional = FramingThresholds()
}

public struct FramingMetric: Codable, Sendable, Equatable {
    public let availability: QualityMetricAvailability
    public let objectFraction: Double?
    public let bounds: NormalizedBounds?
    public let margins: [String: Double]
    public let band: FramingBand
    public let reasons: [String]
    public init(availability: QualityMetricAvailability, objectFraction: Double?, bounds: NormalizedBounds?, margins: [String: Double], band: FramingBand, reasons: [String]) { self.availability = availability; self.objectFraction = objectFraction; self.bounds = bounds; self.margins = margins; self.band = band; self.reasons = reasons }
}

public enum FramingAnalyzer {
    public static func analyze(_ frame: QualityImageFrame, thresholds: FramingThresholds = .provisional) -> FramingMetric {
        guard frame.isAvailable, let mask = frame.objectMask, mask.count == frame.luminance.count, mask.contains(true) else {
            return FramingMetric(availability: .unavailable, objectFraction: nil, bounds: nil, margins: [:], band: .unavailable, reasons: ["framing_object_region_unavailable"])
        }
        let objectIndices = mask.indices.filter { mask[$0] }
        let minX = objectIndices.map { $0 % frame.width }.min() ?? 0
        let maxX = objectIndices.map { $0 % frame.width }.max() ?? 0
        let minY = objectIndices.map { $0 / frame.width }.min() ?? 0
        let maxY = objectIndices.map { $0 / frame.width }.max() ?? 0
        let bounds = NormalizedBounds(minX: Double(minX) / Double(frame.width), minY: Double(minY) / Double(frame.height), maxX: Double(maxX + 1) / Double(frame.width), maxY: Double(maxY + 1) / Double(frame.height))
        let objectFraction = Double(objectIndices.count) / Double(mask.count)
        let margins = ["left": bounds.minX, "top": bounds.minY, "right": 1 - bounds.maxX, "bottom": 1 - bounds.maxY]
        let touchesEdge = margins.values.contains { $0 <= thresholds.minimumMargin }
        let band: FramingBand = objectFraction < thresholds.minimumObjectFraction ? .tooSmall : (objectFraction > thresholds.maximumObjectFraction || touchesEdge ? .cropped : .acceptable)
        var reasons = ["framing_\(band.rawValue)"]
        if touchesEdge { reasons.append("framing_edge_margin") }
        return FramingMetric(availability: .available, objectFraction: objectFraction, bounds: bounds, margins: margins, band: band, reasons: reasons)
    }
}

public enum BackgroundComplexityBand: String, Codable, Sendable, Equatable { case clean, warning, unavailable }

public struct BackgroundComplexityThresholds: Codable, Sendable, Equatable {
    public let warningScore: Double
    public init(warningScore: Double = 0.18) { self.warningScore = max(0, min(1, warningScore)) }
    public static let provisional = BackgroundComplexityThresholds()
}

public struct BackgroundComplexityMetric: Codable, Sendable, Equatable {
    public let availability: QualityMetricAvailability
    public let score: Double?
    public let luminanceVariance: Double?
    public let edgeDensity: Double?
    public let sampledPixelCount: Int
    public let band: BackgroundComplexityBand
    public let reasons: [String]
    public init(availability: QualityMetricAvailability, score: Double?, luminanceVariance: Double?, edgeDensity: Double?, sampledPixelCount: Int, band: BackgroundComplexityBand, reasons: [String]) { self.availability = availability; self.score = score; self.luminanceVariance = luminanceVariance; self.edgeDensity = edgeDensity; self.sampledPixelCount = sampledPixelCount; self.band = band; self.reasons = reasons }
}

/// Bounded background analysis. The object mask is an input contract, not an
/// inferred second segmentation pipeline; object pixels are excluded and only
/// a 32x32 deterministic sample grid is evaluated.
public enum BackgroundComplexityAnalyzer {
    public static let maximumSamples = 1024
    public static func analyze(_ frame: QualityImageFrame, thresholds: BackgroundComplexityThresholds = .provisional) -> BackgroundComplexityMetric {
        guard frame.isAvailable, let mask = frame.objectMask, mask.count == frame.luminance.count else {
            return BackgroundComplexityMetric(availability: .unavailable, score: nil, luminanceVariance: nil, edgeDensity: nil, sampledPixelCount: 0, band: .unavailable, reasons: ["background_object_region_unavailable"])
        }
        let side = min(32, max(1, min(frame.width, frame.height)))
        var samples: [(x: Int, y: Int, value: Double)] = []
        for y in 0..<side {
            for x in 0..<side {
                let sourceX = min(frame.width - 1, Int((Double(x) + 0.5) * Double(frame.width) / Double(side)))
                let sourceY = min(frame.height - 1, Int((Double(y) + 0.5) * Double(frame.height) / Double(side)))
                let index = sourceY * frame.width + sourceX
                if !mask[index] { samples.append((x, y, frame.luminance[index])) }
            }
        }
        guard !samples.isEmpty else {
            return BackgroundComplexityMetric(availability: .unavailable, score: nil, luminanceVariance: nil, edgeDensity: nil, sampledPixelCount: 0, band: .unavailable, reasons: ["background_pixels_unavailable"])
        }
        let mean = samples.reduce(0) { $0 + $1.value } / Double(samples.count)
        let variance = samples.reduce(0) { $0 + ($1.value - mean) * ($1.value - mean) } / Double(samples.count)
        let sampled = Dictionary(uniqueKeysWithValues: samples.map { ("\($0.x):\($0.y)", $0.value) })
        var edgeCount = 0
        var edgePairs = 0
        for sample in samples {
            for neighbour in [(sample.x + 1, sample.y), (sample.x, sample.y + 1)] {
                if let value = sampled["\(neighbour.0):\(neighbour.1)"] {
                    edgePairs += 1
                    if abs(sample.value - value) >= 0.12 { edgeCount += 1 }
                }
            }
        }
        let edgeDensity = edgePairs == 0 ? 0 : Double(edgeCount) / Double(edgePairs)
        let score = min(1, variance * 4 + edgeDensity)
        let band: BackgroundComplexityBand = score >= thresholds.warningScore ? .warning : .clean
        return BackgroundComplexityMetric(availability: .available, score: score, luminanceVariance: variance, edgeDensity: edgeDensity, sampledPixelCount: min(samples.count, maximumSamples), band: band, reasons: ["background_complexity_\(band.rawValue)"])
    }
}

public enum CandidateQualityDecision: String, Codable, Sendable, Equatable { case accept, reject }

public struct CandidateQualityMetrics: Codable, Sendable, Equatable {
    public let sharpness: SharpnessMetric
    public let motionBlur: MotionBlurAssessment
    public let highlightClipping: ClippingMetric
    public let shadowClipping: ClippingMetric
    public let framing: FramingMetric
    public let background: BackgroundComplexityMetric
    public init(sharpness: SharpnessMetric, motionBlur: MotionBlurAssessment, highlightClipping: ClippingMetric, shadowClipping: ClippingMetric, framing: FramingMetric, background: BackgroundComplexityMetric) { self.sharpness = sharpness; self.motionBlur = motionBlur; self.highlightClipping = highlightClipping; self.shadowClipping = shadowClipping; self.framing = framing; self.background = background }
}

public struct QualityDecisionPolicy: Codable, Sendable, Equatable {
    public let rejectUnavailableSharpness: Bool
    public let rejectUnavailableFraming: Bool
    public let rejectUnavailableClipping: Bool
    public init(rejectUnavailableSharpness: Bool = true, rejectUnavailableFraming: Bool = true, rejectUnavailableClipping: Bool = false) { self.rejectUnavailableSharpness = rejectUnavailableSharpness; self.rejectUnavailableFraming = rejectUnavailableFraming; self.rejectUnavailableClipping = rejectUnavailableClipping }
    public static let provisional = QualityDecisionPolicy()
}

public struct QualityDecision: Codable, Sendable, Equatable {
    public let decision: CandidateQualityDecision
    public let reasons: [String]
    public let warnings: [String]
    public let metrics: CandidateQualityMetrics
    public init(decision: CandidateQualityDecision, reasons: [String], warnings: [String], metrics: CandidateQualityMetrics) { self.decision = decision; self.reasons = reasons; self.warnings = warnings; self.metrics = metrics }
    public var isAcceptable: Bool { decision == .accept }
}

/// Authoritative M04 candidate decision. Reason ordering is fixed so logs and
/// later Windows analysis are stable across platforms and repeated runs.
public enum QualityDecisionEngine {
    public static func evaluate(_ metrics: CandidateQualityMetrics, policy: QualityDecisionPolicy = .provisional) -> QualityDecision {
        var hard: [String] = []
        var warnings: [String] = []
        if metrics.sharpness.band == .reject || (metrics.sharpness.band == .unavailable && policy.rejectUnavailableSharpness) { hard.append(metrics.sharpness.band == .unavailable ? "sharpness_unavailable" : metrics.sharpness.reasonCode) }
        else if metrics.sharpness.band == .warn { warnings.append(metrics.sharpness.reasonCode) }
        if metrics.motionBlur.risk == .highRisk { hard.append(contentsOf: metrics.motionBlur.reasons) }
        else if metrics.motionBlur.risk == .warning || metrics.motionBlur.risk == .unavailable { warnings.append(contentsOf: metrics.motionBlur.reasons) }
        if metrics.highlightClipping.band == .reject { hard.append(contentsOf: metrics.highlightClipping.reasons.filter { $0.hasSuffix("_reject") }) }
        else if metrics.highlightClipping.band == .unavailable {
            if policy.rejectUnavailableClipping { hard.append(contentsOf: metrics.highlightClipping.reasons) } else { warnings.append(contentsOf: metrics.highlightClipping.reasons) }
        }
        else if metrics.highlightClipping.band == .warn { warnings.append(contentsOf: metrics.highlightClipping.reasons) }
        if metrics.shadowClipping.band == .reject { hard.append(contentsOf: metrics.shadowClipping.reasons.filter { $0.hasSuffix("_reject") }) }
        else if metrics.shadowClipping.band == .unavailable {
            if policy.rejectUnavailableClipping { hard.append(contentsOf: metrics.shadowClipping.reasons) } else { warnings.append(contentsOf: metrics.shadowClipping.reasons) }
        }
        else if metrics.shadowClipping.band == .warn { warnings.append(contentsOf: metrics.shadowClipping.reasons) }
        if metrics.framing.band == .tooSmall || metrics.framing.band == .cropped || (metrics.framing.band == .unavailable && policy.rejectUnavailableFraming) { hard.append(contentsOf: metrics.framing.reasons) }
        if metrics.background.band == .warning || metrics.background.band == .unavailable { warnings.append(contentsOf: metrics.background.reasons) }
        func unique(_ values: [String]) -> [String] { var seen = Set<String>(); return values.filter { seen.insert($0).inserted } }
        let uniqueHard = unique(hard)
        let uniqueWarnings = unique(warnings)
        return QualityDecision(decision: uniqueHard.isEmpty ? .accept : .reject, reasons: uniqueHard, warnings: uniqueWarnings, metrics: metrics)
    }
}

/// The single production-used quality seam. Camera/preview adapters provide a
/// normalized candidate frame and the already-owned M03 motion binding; every
/// M04 metric is evaluated from the selected versioned preset here.
public struct M04CandidateFrameInput: Sendable, Equatable {
    public let sessionID: String
    public let captureID: String
    public let sequence: Int
    public let monotonicTimestamp: TimeInterval
    public let frame: QualityImageFrame
    public let motion: MotionCaptureBinding?
    public let pose: PoseCaptureBinding?
    public init(sessionID: String, captureID: String = UUID().uuidString, sequence: Int, monotonicTimestamp: TimeInterval, frame: QualityImageFrame, motion: MotionCaptureBinding? = nil, pose: PoseCaptureBinding? = nil) {
        self.sessionID = sessionID; self.captureID = captureID; self.sequence = sequence; self.monotonicTimestamp = monotonicTimestamp; self.frame = frame; self.motion = motion; self.pose = pose
    }
}

public struct M04CandidateQualityEvaluation: Sendable, Equatable {
    public let input: M04CandidateFrameInput
    public let quality: QualityDecision
    public init(input: M04CandidateFrameInput, quality: QualityDecision) { self.input = input; self.quality = quality }
}

public struct M04CandidateQualityRuntime: Sendable, Equatable {
    public let preset: PackagingPreset
    public let decisionPolicy: QualityDecisionPolicy
    public init(preset: PackagingPreset, decisionPolicy: QualityDecisionPolicy = .provisional) { self.preset = preset; self.decisionPolicy = decisionPolicy }
    public func evaluate(_ input: M04CandidateFrameInput) -> M04CandidateQualityEvaluation {
        let quality = evaluateQuality(frame: input.frame, motion: input.motion)
        return M04CandidateQualityEvaluation(input: input, quality: quality)
    }
    public func evaluateQuality(frame: QualityImageFrame, motion: MotionCaptureBinding?) -> QualityDecision {
        let sharpness = SharpnessAnalyzer.analyze(frame, thresholds: preset.quality.sharpness)
        let motionBlur = MotionBlurAnalyzer.analyze(sharpness: sharpness, motion: motion)
        let highlight = LuminanceClippingAnalyzer.highlight(frame, thresholds: preset.quality.highlight)
        let shadow = LuminanceClippingAnalyzer.shadow(frame, thresholds: preset.quality.shadow)
        let framing = FramingAnalyzer.analyze(frame, thresholds: preset.quality.framing)
        let background = BackgroundComplexityAnalyzer.analyze(frame, thresholds: preset.quality.background)
        return QualityDecisionEngine.evaluate(CandidateQualityMetrics(sharpness: sharpness, motionBlur: motionBlur, highlightClipping: highlight, shadowClipping: shadow, framing: framing, background: background), policy: decisionPolicy)
    }
}

public struct QualityCandidateLog: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let sessionID: String
    public let captureID: String
    public let sequence: Int
    public let monotonicTimestamp: TimeInterval
    public let decision: CandidateQualityDecision
    public let reasons: [String]
    public let warnings: [String]
    public let metrics: CandidateQualityMetrics
    public let manualAudit: ManualCaptureAudit?
    public init(sessionID: String, captureID: String, sequence: Int, monotonicTimestamp: TimeInterval, decision: QualityDecision, manualAudit: ManualCaptureAudit? = nil) {
        self.sessionID = QualityLogSanitizer.identifier(sessionID)
        self.captureID = QualityLogSanitizer.identifier(captureID)
        self.sequence = max(0, sequence)
        self.monotonicTimestamp = monotonicTimestamp.isFinite ? monotonicTimestamp : 0
        self.decision = decision.decision
        self.reasons = Array(decision.reasons.prefix(32)).map(QualityLogSanitizer.reason)
        self.warnings = Array(decision.warnings.prefix(32)).map(QualityLogSanitizer.reason)
        self.metrics = decision.metrics
        self.manualAudit = manualAudit
        self.id = "\(self.sessionID):\(self.captureID):\(self.sequence)"
    }
}

public enum QualityLogSanitizer {
    public static func identifier(_ value: String) -> String {
        let filtered = value.map { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" ? $0 : "_" }
        return String(filtered.prefix(96)).isEmpty ? "unavailable" : String(filtered.prefix(96))
    }
    public static func reason(_ value: String) -> String { String(value.filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }.prefix(96)) }
}

public enum QualityLogStoreError: Error, Sendable, Equatable { case invalidEntry, corruptLog }

public extension SessionStorageLayout {
    var qualityLog: URL { sessionRoot.appendingPathComponent("quality-candidates.jsonl") }
}

/// Rejected candidates are diagnostics, not accepted-session records. This
/// actor writes a bounded JSONL sidecar atomically so a crash during a rejected
/// candidate cannot corrupt source images or the canonical session state.
public actor QualityCandidateLogStore {
    private let url: URL
    private let fileManager: FileManager
    private let maximumRecords: Int
    public init(layout: SessionStorageLayout, maximumRecords: Int = 2048, fileManager: FileManager = .default) { self.url = layout.qualityLog; self.maximumRecords = max(1, maximumRecords); self.fileManager = fileManager }

    public func append(_ entry: QualityCandidateLog) throws {
        guard entry.sequence >= 0, entry.monotonicTimestamp.isFinite else { throw QualityLogStoreError.invalidEntry }
        var entries = try load()
        entries.append(entry)
        if entries.count > maximumRecords { entries.removeFirst(entries.count - maximumRecords) }
        try write(entries)
    }

    public func snapshot() throws -> [QualityCandidateLog] { try load() }

    private func load() throws -> [QualityCandidateLog] {
        guard fileManager.fileExists(atPath: url.path) else { return [] }
        do {
            let data = try Data(contentsOf: url)
            return try data.split(separator: 10).filter { !$0.isEmpty }.map { try JSONDecoder().decode(QualityCandidateLog.self, from: Data($0)) }
        } catch { throw QualityLogStoreError.corruptLog }
    }

    private func write(_ entries: [QualityCandidateLog]) throws {
        try fileManager.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        var data = Data()
        for entry in entries { data.append(try encoder.encode(entry)); data.append(10) }
        try data.write(to: url, options: .atomic)
    }
}

public struct CoverageRingDefinition: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let minimumElevation: Double
    public let maximumElevation: Double
    public let required: Bool
    public init(id: String, minimumElevation: Double, maximumElevation: Double, required: Bool = true) { self.id = id; self.minimumElevation = minimumElevation; self.maximumElevation = max(minimumElevation, maximumElevation); self.required = required }
}

public struct OrbitCoverageConfiguration: Codable, Sendable, Equatable {
    public let azimuthBinCount: Int
    public let rings: [CoverageRingDefinition]
    /// Strict capture order (see OrbitGuidance.strictOrderStep): photos must follow the rings
    /// in order and, within a ring, neighbouring wedges in one direction so consecutive photos
    /// overlap. Out-of-order captures are refused and never counted.
    public let strictOrder: Bool
    public init(azimuthBinCount: Int = 16, rings: [CoverageRingDefinition] = OrbitCoverageConfiguration.standardRings, strictOrder: Bool = false) { self.azimuthBinCount = max(1, azimuthBinCount); self.rings = rings; self.strictOrder = strictOrder }
    private enum CodingKeys: String, CodingKey { case azimuthBinCount, rings, strictOrder }
    /// Contexts persisted before strict order existed decode as not strict.
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        azimuthBinCount = try container.decode(Int.self, forKey: .azimuthBinCount)
        rings = try container.decode([CoverageRingDefinition].self, forKey: .rings)
        strictOrder = try container.decodeIfPresent(Bool.self, forKey: .strictOrder) ?? false
    }
    /// Five tabletop-reachable rings, all required, 10 deg apart (centres 10..50 deg above the
    /// object center). With 16 wedges (22.5 deg) per ring neighbouring photos overlap enough for
    /// reconstruction: a 17-photo, 45-deg tabletop scan registered only 3 photos in COLMAP.
    /// Below 5 deg (lens at or under the table) and from 55 deg up is out of range.
    public static let standardRings = [CoverageRingDefinition(id: "h10", minimumElevation: 5, maximumElevation: 15), CoverageRingDefinition(id: "h20", minimumElevation: 15, maximumElevation: 25), CoverageRingDefinition(id: "h30", minimumElevation: 25, maximumElevation: 35), CoverageRingDefinition(id: "h40", minimumElevation: 35, maximumElevation: 45), CoverageRingDefinition(id: "h50", minimumElevation: 45, maximumElevation: 55)]
}

public struct CoverageSector: Codable, Sendable, Equatable, Hashable, Identifiable {
    public let ringID: String
    public let azimuthIndex: Int
    public let id: String
    public init(ringID: String, azimuthIndex: Int) { self.ringID = ringID; self.azimuthIndex = azimuthIndex; self.id = "\(ringID)-a\(azimuthIndex)" }
}

public struct CoveragePoseObservation: Codable, Sendable, Equatable {
    public let captureID: String
    public let sector: CoverageSector?
    public let azimuthDegrees: Double?
    public let elevationDegrees: Double?
    public let status: String
    /// AR world identity of the object center this observation was measured around; nil
    /// for world-origin (pre-center) observations.
    public let frameID: String?
    public init(captureID: String, sector: CoverageSector?, azimuthDegrees: Double?, elevationDegrees: Double?, status: String, frameID: String? = nil) { self.captureID = captureID; self.sector = sector; self.azimuthDegrees = azimuthDegrees; self.elevationDegrees = elevationDegrees; self.status = status; self.frameID = frameID }
}

public struct OrbitCoverageSnapshot: Codable, Sendable, Equatable {
    public let configuration: OrbitCoverageConfiguration
    public let capturedSectors: [CoverageSector]
    public let missingSectors: [CoverageSector]
    public let duplicateCaptureIDs: [String]
    public let invalidCaptureIDs: [String]
    public let observations: [CoveragePoseObservation]
    public let completionFraction: Double
    public let isComplete: Bool
    public init(configuration: OrbitCoverageConfiguration, capturedSectors: [CoverageSector], missingSectors: [CoverageSector], duplicateCaptureIDs: [String], invalidCaptureIDs: [String], observations: [CoveragePoseObservation]) {
        // Optional-ring wedges are kept as evidence but do not count toward completion.
        let requiredCaptured = capturedSectors.filter { sector in configuration.rings.first { $0.id == sector.ringID }?.required ?? true }.count
        self.configuration = configuration; self.capturedSectors = capturedSectors; self.missingSectors = missingSectors; self.duplicateCaptureIDs = duplicateCaptureIDs; self.invalidCaptureIDs = invalidCaptureIDs; self.observations = observations; self.completionFraction = missingSectors.isEmpty && requiredCaptured > 0 ? 1 : Double(requiredCaptured) / Double(max(1, requiredCaptured + missingSectors.count)); self.isComplete = missingSectors.isEmpty && requiredCaptured > 0
    }
}

/// Where the packaged object sits in the AR world (metres, ARKit world frame). The AR world
/// origin is wherever the phone was when the session started, so orbit azimuth/elevation are
/// only meaningful relative to this point. `worldIdentity` names the AR world the point belongs
/// to; after a tracking reset or a new session the point is invalid and must be set again.
public struct ObjectCenter: Codable, Sendable, Equatable {
    public let position: [Double]
    public let method: String
    public let worldIdentity: String
    public let setAt: Date
    /// Where the package touches the table (raycast hit); the center is this point raised by
    /// half the package height. Nil for centers not derived from a base point.
    public let basePosition: [Double]?
    public let packageHeightMeters: Double?
    /// "operator_entered" or "package_type_default".
    public let heightSource: String?
    public init(position: [Double], method: String, worldIdentity: String, setAt: Date = Date(), basePosition: [Double]? = nil, packageHeightMeters: Double? = nil, heightSource: String? = nil) { self.position = position; self.method = method; self.worldIdentity = worldIdentity; self.setAt = setAt; self.basePosition = basePosition; self.packageHeightMeters = packageHeightMeters; self.heightSource = heightSource }
    public var isValid: Bool { position.count == 3 && position.allSatisfy(\.isFinite) }
}

/// A horizontal-surface raycast hit at the crosshair, with the camera position at that time.
public struct BasePlaneHit: Sendable, Equatable {
    public let position: [Double]
    public let normal: [Double]
    public let cameraPosition: [Double]
    public let method: String
    public let worldIdentity: String
    public init(position: [Double], normal: [Double], cameraPosition: [Double], method: String, worldIdentity: String) { self.position = position; self.normal = normal; self.cameraPosition = cameraPosition; self.method = method; self.worldIdentity = worldIdentity }
}

public enum ObjectCenterRejection: String, Error, Sendable, Equatable {
    case tooFar = "base_point_too_far"
    case tooNear = "base_point_too_near"
    case tooFarBelow = "base_point_too_far_below"
    case notHorizontal = "base_point_not_horizontal"
    case invalidHeight = "package_height_invalid"
    case invalidHit = "base_point_invalid"

    public var message: String {
        switch self {
        case .tooFar: return "Aim at where the package touches the table — that point is more than 1.5 m away; step closer"
        case .tooNear: return "Aim at where the package touches the table — that point is closer than 10 cm; step back"
        case .tooFarBelow: return "Aim at where the package touches the table — that point is more than 60 cm below the phone (the floor?)"
        case .notHorizontal: return "Aim at where the package touches the table — the crosshair is not on a flat, level surface"
        case .invalidHeight: return "Set the package height first"
        case .invalidHit: return "Aim at where the package touches the table and try again"
        }
    }
}

/// Conservative standing heights (metres) used until the operator enters the real one.
public enum PackageHeightDefaults {
    public static func meters(for type: PackageType) -> Double {
        switch type {
        case .bottle: return 0.20
        case .jar: return 0.12
        case .jerrycan: return 0.30
        case .tube: return 0.15
        case .sachet: return 0.10
        case .other: return 0.15
        }
    }
    public static let range: ClosedRange<Double> = 0.02...1.0
}

public enum ObjectCenterBuilder {
    public static let maximumDistance = 1.5
    public static let minimumDistance = 0.1
    /// A table-top base point is never far below a hand-held phone; a deeper hit is the floor.
    public static let maximumDropBelowCamera = 0.6
    /// cos(15 deg): the surface normal must be within 15 deg of world up.
    public static let minimumUpComponent = 0.966

    /// Center = base point + up x (height / 2) in the gravity-aligned ARKit world (y up).
    /// Rejects hits that are too far/near the camera, more than 0.6 m below it, or not level.
    public static func center(from hit: BasePlaneHit, packageHeight: Double, heightSource: String, at date: Date = Date()) -> Result<ObjectCenter, ObjectCenterRejection> {
        guard hit.position.count == 3, hit.cameraPosition.count == 3, hit.normal.count == 3, (hit.position + hit.cameraPosition + hit.normal).allSatisfy(\.isFinite) else { return .failure(.invalidHit) }
        guard packageHeight.isFinite, PackageHeightDefaults.range.contains(packageHeight) else { return .failure(.invalidHeight) }
        let distance = sqrt(zip(hit.position, hit.cameraPosition).reduce(0.0) { $0 + ($1.0 - $1.1) * ($1.0 - $1.1) })
        if distance > maximumDistance { return .failure(.tooFar) }
        if distance < minimumDistance { return .failure(.tooNear) }
        if hit.cameraPosition[1] - hit.position[1] > maximumDropBelowCamera { return .failure(.tooFarBelow) }
        let length = sqrt(hit.normal.reduce(0.0) { $0 + $1 * $1 })
        guard length > 1e-9, hit.normal[1] / length >= minimumUpComponent else { return .failure(.notHorizontal) }
        let position = [hit.position[0], hit.position[1] + packageHeight / 2, hit.position[2]]
        return .success(ObjectCenter(position: position, method: hit.method, worldIdentity: hit.worldIdentity, setAt: date, basePosition: hit.position, packageHeightMeters: packageHeight, heightSource: heightSource))
    }
}

public enum CoveragePoseMapper {
    /// `center` (x, y, z in the AR world) makes azimuth/elevation relative to the object;
    /// nil keeps the historical world-origin-relative mapping.
    public static func map(captureID: String, pose: PoseSample?, configuration: OrbitCoverageConfiguration, center: [Double]? = nil) -> CoveragePoseObservation {
        guard let pose, pose.tracking == .normal, pose.hasValidTransform, pose.transform.count == 16 else { return CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: "pose_unavailable") }
        let origin = center ?? [0, 0, 0]
        guard origin.count == 3, origin.allSatisfy(\.isFinite) else { return CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: "object_center_invalid") }
        let x = pose.transform[3] - origin[0], y = pose.transform[7] - origin[1], z = pose.transform[11] - origin[2]
        let radius = sqrt(x * x + z * z)
        guard radius > 1e-9 else { return CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: "pose_radius_unavailable") }
        let azimuth = (atan2(x, -z) * 180 / Double.pi + 360).truncatingRemainder(dividingBy: 360)
        let rawElevation = atan2(y, radius) * 180 / Double.pi
        // A pose synthesized from tan(boundary) can round a few ulps below its
        // configured edge. Snap only machine-noise-sized deltas so half-open
        // ring boundaries remain deterministic without swallowing real neighbors.
        let boundaries = configuration.rings.flatMap { [$0.minimumElevation, $0.maximumElevation] }
        let elevation = boundaries.first(where: { abs(rawElevation - $0) <= 1e-10 }) ?? rawElevation
        guard let ring = configuration.rings.first(where: { elevation >= $0.minimumElevation && elevation < $0.maximumElevation }) else { return CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: azimuth, elevationDegrees: elevation, status: "elevation_out_of_range") }
        let index = min(configuration.azimuthBinCount - 1, max(0, Int(azimuth / 360 * Double(configuration.azimuthBinCount))))
        return CoveragePoseObservation(captureID: captureID, sector: CoverageSector(ringID: ring.id, azimuthIndex: index), azimuthDegrees: azimuth, elevationDegrees: elevation, status: "available")
    }
}

public struct OrbitCoverageModel: Sendable, Equatable {
    public let configuration: OrbitCoverageConfiguration
    private var captured: Set<CoverageSector> = []
    private var duplicateIDs: [String] = []
    private var invalidIDs: [String] = []
    private var recordedObservations: [CoveragePoseObservation] = []
    public init(configuration: OrbitCoverageConfiguration = OrbitCoverageConfiguration()) { self.configuration = configuration }
    public init(snapshot: OrbitCoverageSnapshot) {
        self.configuration = snapshot.configuration
        self.captured = Set(snapshot.capturedSectors)
        self.duplicateIDs = snapshot.duplicateCaptureIDs
        self.invalidIDs = snapshot.invalidCaptureIDs
        self.recordedObservations = snapshot.observations
    }
    /// Coverage is admitted only from the accepted-capture pose binding. Raw
    /// preview poses cannot create coverage evidence.
    public mutating func observe(captureID: String, poseBinding: PoseCaptureBinding?, center: [Double]? = nil, frameID: String? = nil) -> CoveragePoseObservation {
        let observation: CoveragePoseObservation
        guard let poseBinding, poseBinding.captureID == captureID else {
            observation = CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: poseBinding == nil ? "pose_unavailable" : "pose_capture_mismatch")
            recordedObservations.append(observation); invalidIDs.append(captureID); return observation
        }
        guard poseBinding.aligned.status == "available", let pose = poseBinding.aligned.sample else {
            observation = CoveragePoseObservation(captureID: captureID, sector: nil, azimuthDegrees: nil, elevationDegrees: nil, status: "pose_\(poseBinding.aligned.status)")
            recordedObservations.append(observation); invalidIDs.append(captureID); return observation
        }
        let mapped = CoveragePoseMapper.map(captureID: captureID, pose: pose, configuration: configuration, center: center)
        // Strict order: a photo of any wedge other than the allowed next one is not counted.
        let inOrder = mapped.status != "available" || !configuration.strictOrder || OrbitGuidance.allowsInOrder(mapped.sector, snapshot: snapshot())
        observation = CoveragePoseObservation(captureID: mapped.captureID, sector: inOrder ? mapped.sector : nil, azimuthDegrees: mapped.azimuthDegrees, elevationDegrees: mapped.elevationDegrees, status: inOrder ? mapped.status : "capture_out_of_order", frameID: frameID)
        recordedObservations.append(observation)
        guard let sector = observation.sector, observation.status == "available" else { invalidIDs.append(captureID); return observation }
        if captured.contains(sector) { duplicateIDs.append(captureID) } else { captured.insert(sector) }
        return observation
    }
    public func snapshot() -> OrbitCoverageSnapshot {
        let all = configuration.rings.flatMap { ring in (0..<configuration.azimuthBinCount).map { CoverageSector(ringID: ring.id, azimuthIndex: $0) } }
        let requiredRings = Set(configuration.rings.filter(\.required).map(\.id))
        return OrbitCoverageSnapshot(configuration: configuration, capturedSectors: all.filter { captured.contains($0) }, missingSectors: all.filter { !captured.contains($0) && requiredRings.contains($0.ringID) }, duplicateCaptureIDs: duplicateIDs, invalidCaptureIDs: invalidIDs, observations: recordedObservations)
    }
}

public enum CoverageDisplayStatus: String, Codable, Sendable, Equatable { case captured, targeted, missing, unavailable }

public struct CoverageDisplayItem: Sendable, Equatable, Identifiable {
    public let sector: CoverageSector
    public let status: CoverageDisplayStatus
    public let label: String
    public init(sector: CoverageSector, status: CoverageDisplayStatus) { self.sector = sector; self.status = status; self.label = "\(OrbitGuidance.shortName(ringID: sector.ringID)) sector \(sector.azimuthIndex + 1) \(status.rawValue)" }
    public var id: String { sector.id }
}

public struct CoverageViewModel: Sendable, Equatable {
    public let items: [CoverageDisplayItem]
    public let statusText: String
    public let accessibilityText: String
    public init(snapshot: OrbitCoverageSnapshot, targeted: CoverageSector? = nil) {
        let unavailable = snapshot.configuration.rings.isEmpty || (!snapshot.invalidCaptureIDs.isEmpty && snapshot.capturedSectors.isEmpty)
        items = snapshot.missingSectors.sorted { $0.id < $1.id }.map { CoverageDisplayItem(sector: $0, status: $0 == targeted ? .targeted : (unavailable ? .unavailable : .missing)) } + snapshot.capturedSectors.sorted { $0.id < $1.id }.map { CoverageDisplayItem(sector: $0, status: .captured) }
        if unavailable { statusText = "Coverage evidence unavailable" }
        else if snapshot.isComplete { statusText = "Coverage complete" }
        else { statusText = "Coverage \(Int(snapshot.completionFraction * 100)) percent; \(snapshot.missingSectors.count) sectors missing" }
        accessibilityText = items.map { $0.label }.joined(separator: ", ")
    }
}

public struct AutoCaptureInput: Sendable, Equatable {
    public let monotonicTimestamp: TimeInterval
    public let poseEligible: Bool
    public let targetSector: CoverageSector?
    public let quality: QualityDecision
    public let overlapAllowed: Bool
    public let duplicateDecision: DuplicateDecision?
    public let admission: CaptureAdmissionController
    /// False when the live pose is not on the strict-order next wedge.
    public let inOrder: Bool
    public init(monotonicTimestamp: TimeInterval, poseEligible: Bool, targetSector: CoverageSector?, quality: QualityDecision, overlapAllowed: Bool, duplicateDecision: DuplicateDecision? = nil, admission: CaptureAdmissionController, inOrder: Bool = true) { self.monotonicTimestamp = monotonicTimestamp; self.poseEligible = poseEligible; self.targetSector = targetSector; self.quality = quality; self.overlapAllowed = overlapAllowed; self.duplicateDecision = duplicateDecision; self.admission = admission; self.inOrder = inOrder }
}

public struct AutoCaptureDecision: Sendable, Equatable {
    public let allowed: Bool
    public let reasons: [String]
    public init(allowed: Bool, reasons: [String]) { self.allowed = allowed; self.reasons = reasons }
}

public struct AutoCaptureController: Sendable, Equatable {
    public let cooldownSeconds: TimeInterval
    public private(set) var inFlight = false
    public private(set) var cooldownUntil: TimeInterval?
    public init(cooldownSeconds: TimeInterval = 0.75) { self.cooldownSeconds = max(0, cooldownSeconds) }
    public func evaluate(_ input: AutoCaptureInput) -> AutoCaptureDecision {
        var reasons: [String] = []
        if inFlight { reasons.append("auto_capture_in_flight") }
        if let cooldownUntil, input.monotonicTimestamp < cooldownUntil { reasons.append("auto_capture_cooldown") }
        if !input.poseEligible { reasons.append("pose_ineligible") }
        if input.targetSector == nil { reasons.append("coverage_target_missing") }
        if !input.quality.isAcceptable { reasons.append(contentsOf: input.quality.reasons) }
        if !input.overlapAllowed { reasons.append("overlap_not_allowed") }
        if !input.inOrder { reasons.append("capture_out_of_order") }
        if input.duplicateDecision?.isDuplicate == true { reasons.append(input.duplicateDecision?.reasonCode ?? "near_duplicate_candidate") }
        if !input.admission.allowsCapture { reasons.append(input.admission.rejectReason() ?? "capture_admission_blocked") }
        return AutoCaptureDecision(allowed: reasons.isEmpty, reasons: reasons)
    }
    public mutating func begin(_ input: AutoCaptureInput) -> AutoCaptureDecision { let decision = evaluate(input); if decision.allowed { inFlight = true }; return decision }
    public mutating func complete(success: Bool, monotonicTimestamp: TimeInterval) { inFlight = false; if success { cooldownUntil = monotonicTimestamp + cooldownSeconds } }
    public mutating func resetAfterRejectedCandidate() { inFlight = false }
}

/// Production adapter for the existing health-gated still-capture owner.
public actor GuidedAutoCaptureService {
    private let stillCapture: AdmissionControlledStillCaptureService
    private var controller: AutoCaptureController
    public init(stillCapture: AdmissionControlledStillCaptureService, cooldownSeconds: TimeInterval = 0.75) { self.stillCapture = stillCapture; self.controller = AutoCaptureController(cooldownSeconds: cooldownSeconds) }
    public func request(captureID: String, input: AutoCaptureInput) async -> (decision: AutoCaptureDecision, result: StillCaptureResult?) {
        let decision = controller.begin(input)
        guard decision.allowed else { return (decision, nil) }
        let result = await stillCapture.capture(captureID: captureID)
        if case .accepted = result { controller.complete(success: true, monotonicTimestamp: input.monotonicTimestamp) }
        else { controller.resetAfterRejectedCandidate() }
        return (decision, result)
    }
    public func requestManual(captureID: String, monotonicTimestamp: TimeInterval) async -> StillCaptureResult {
        controller.resetAfterRejectedCandidate()
        let result = await stillCapture.capture(captureID: captureID)
        if case .accepted(let still) = result {
            controller.complete(success: true, monotonicTimestamp: still.monotonicTimestamp ?? monotonicTimestamp)
        } else {
            controller.resetAfterRejectedCandidate()
        }
        return result
    }
    public func resetForManualCapture() { controller.resetAfterRejectedCandidate() }
}

public struct DuplicatePolicy: Codable, Sendable, Equatable {
    public let maximumTranslationMeters: Double
    public let maximumElevationDifference: Double
    public let maximumSignatureDistance: Int
    public init(maximumTranslationMeters: Double = 0.04, maximumElevationDifference: Double = 4, maximumSignatureDistance: Int = 2) { self.maximumTranslationMeters = max(0, maximumTranslationMeters); self.maximumElevationDifference = max(0, maximumElevationDifference); self.maximumSignatureDistance = max(0, maximumSignatureDistance) }
    public static let provisional = DuplicatePolicy()
}

public struct DuplicateEvidence: Sendable, Equatable {
    public let captureID: String
    public let pose: PoseSample?
    public let poseBinding: PoseCaptureBinding?
    public let visualSignature: [UInt8]?
    public init(captureID: String, pose: PoseSample?, visualSignature: [UInt8]? = nil) { self.captureID = captureID; self.pose = pose; self.poseBinding = nil; self.visualSignature = visualSignature }
    public init(captureID: String, poseBinding: PoseCaptureBinding?, visualSignature: [UInt8]? = nil) { self.captureID = captureID; self.pose = nil; self.poseBinding = poseBinding; self.visualSignature = visualSignature }
}

public struct DuplicateDecision: Sendable, Equatable {
    public let isDuplicate: Bool
    public let reasonCode: String
    public let matchedCaptureID: String?
    public init(isDuplicate: Bool, reasonCode: String, matchedCaptureID: String? = nil) { self.isDuplicate = isDuplicate; self.reasonCode = reasonCode; self.matchedCaptureID = matchedCaptureID }
}

public enum NearDuplicateDetector {
    public static func evaluate(candidate: DuplicateEvidence, accepted: [DuplicateEvidence], configuration: OrbitCoverageConfiguration = OrbitCoverageConfiguration(), policy: DuplicatePolicy = .provisional, center: [Double]? = nil) -> DuplicateDecision {
        guard let candidatePose = pose(for: candidate), candidatePose.tracking == .normal, candidatePose.hasValidTransform else { return DuplicateDecision(isDuplicate: false, reasonCode: "duplicate_pose_unavailable") }
        guard let candidatePosition = position(candidatePose) else { return DuplicateDecision(isDuplicate: false, reasonCode: "duplicate_pose_unavailable") }
        let candidateObservation = CoveragePoseMapper.map(captureID: candidate.captureID, pose: candidatePose, configuration: configuration, center: center)
        for previous in accepted {
            guard let previousPose = pose(for: previous), previousPose.tracking == .normal, let previousPosition = position(previousPose) else { continue }
            let previousObservation = CoveragePoseMapper.map(captureID: previous.captureID, pose: previousPose, configuration: configuration, center: center)
            let squaredDistances = zip(candidatePosition, previousPosition).map { lhs, rhs in (lhs - rhs) * (lhs - rhs) }
            let distance = sqrt(squaredDistances.reduce(0, +))
            let elevationDelta = abs((candidateObservation.elevationDegrees ?? 0) - (previousObservation.elevationDegrees ?? 0))
            let signatureMatch = signaturesMatch(candidate.visualSignature, previous.visualSignature, maximumDistance: policy.maximumSignatureDistance)
            let withinTranslation = distance <= policy.maximumTranslationMeters + 1e-10
            let withinElevation = elevationDelta <= policy.maximumElevationDifference + 1e-10
            if candidateObservation.sector != nil, candidateObservation.sector == previousObservation.sector, (withinTranslation && withinElevation) || signatureMatch {
                return DuplicateDecision(isDuplicate: true, reasonCode: "near_duplicate_candidate", matchedCaptureID: previous.captureID)
            }
        }
        return DuplicateDecision(isDuplicate: false, reasonCode: "useful_candidate")
    }

    private static func pose(for evidence: DuplicateEvidence) -> PoseSample? {
        if let binding = evidence.poseBinding {
            guard binding.captureID == evidence.captureID, binding.aligned.status == "available" else { return nil }
            return binding.aligned.sample
        }
        return evidence.pose
    }
    private static func position(_ pose: PoseSample) -> [Double]? { guard pose.transform.count == 16 else { return nil }; return [pose.transform[3], pose.transform[7], pose.transform[11]] }
    private static func signaturesMatch(_ lhs: [UInt8]?, _ rhs: [UInt8]?, maximumDistance: Int) -> Bool { guard let lhs, let rhs, lhs.count == rhs.count else { return false }; return zip(lhs, rhs).reduce(0) { $0 + ($1.0 == $1.1 ? 0 : 1) } <= maximumDistance }
}

public struct RingCoverageRequirement: Codable, Sendable, Equatable, Identifiable {
    public let ringID: String
    public let minimumSectorCount: Int
    public let required: Bool
    public init(ringID: String, minimumSectorCount: Int, required: Bool = true) { self.ringID = ringID; self.minimumSectorCount = max(0, minimumSectorCount); self.required = required }
    public var id: String { ringID }
}

public struct StandardBottleCoveragePolicy: Codable, Sendable, Equatable {
    public let requirements: [RingCoverageRequirement]
    public init(requirements: [RingCoverageRequirement] = OrbitCoverageConfiguration.standardRings.map { RingCoverageRequirement(ringID: $0.id, minimumSectorCount: 16) }) { self.requirements = requirements }
    public static let standard = StandardBottleCoveragePolicy()
}

public struct RingCoverageStatus: Codable, Sendable, Equatable, Identifiable {
    public let ringID: String
    public let capturedSectorCount: Int
    public let minimumSectorCount: Int
    public let missing: Bool
    public var id: String { ringID }
}

public struct RingCoverageEvaluation: Codable, Sendable, Equatable {
    public let statuses: [RingCoverageStatus]
    public let missingRingIDs: [String]
    public let isComplete: Bool
    public let guidance: [String]
    public init(snapshot: OrbitCoverageSnapshot, policy: StandardBottleCoveragePolicy = .standard) {
        statuses = policy.requirements.map { requirement in
            let count = snapshot.capturedSectors.filter { $0.ringID == requirement.ringID }.count
            return RingCoverageStatus(ringID: requirement.ringID, capturedSectorCount: count, minimumSectorCount: requirement.minimumSectorCount, missing: requirement.required && count < requirement.minimumSectorCount)
        }
        missingRingIDs = statuses.filter(\.missing).map(\.ringID)
        isComplete = missingRingIDs.isEmpty
        guidance = missingRingIDs.map { "Capture more \(OrbitGuidance.shortName(ringID: $0)) ring sectors" }
    }
}

public enum CapturePassID: String, Codable, Sendable, Equatable, Hashable, CaseIterable { case standard, shoulder, neck, closure, base }

public struct CapturePassMetadata: Codable, Sendable, Equatable {
    public let passID: CapturePassID
    public let required: Bool
    public let evidenceStatus: String
    public init(passID: CapturePassID, required: Bool, evidenceStatus: String) { self.passID = passID; self.required = required; self.evidenceStatus = evidenceStatus }
}

public struct DetailPassPolicy: Codable, Sendable, Equatable {
    public let passID: CapturePassID
    public let minimumFramingFraction: Double
    public let minimumSectorCount: Int
    public let required: Bool
    public init(passID: CapturePassID, minimumFramingFraction: Double = 0.12, minimumSectorCount: Int = 2, required: Bool = true) { self.passID = passID; self.minimumFramingFraction = max(0, min(1, minimumFramingFraction)); self.minimumSectorCount = max(0, minimumSectorCount); self.required = required }
}

public struct DetailPassEvaluation: Codable, Sendable, Equatable {
    public let metadata: CapturePassMetadata
    public let capturedSectorCount: Int
    public let missingGuidance: [String]
    public let isComplete: Bool
    public init(snapshot: OrbitCoverageSnapshot, framing: FramingMetric, policy: DetailPassPolicy) {
        let count = snapshot.capturedSectors.filter { $0.ringID == policy.passID.rawValue }.count
        let framingOkay = framing.band == .acceptable && (framing.objectFraction ?? 0) >= policy.minimumFramingFraction
        capturedSectorCount = count
        missingGuidance = count < policy.minimumSectorCount ? ["Capture missing \(policy.passID.rawValue) detail sectors"] : (framingOkay ? [] : ["Move closer while keeping the supported main camera lens and safe margins"])
        isComplete = policy.required && count >= policy.minimumSectorCount && framingOkay
        metadata = CapturePassMetadata(passID: policy.passID, required: policy.required, evidenceStatus: isComplete ? "complete" : (snapshot.invalidCaptureIDs.isEmpty ? "incomplete" : "pose_evidence_unavailable"))
    }
}

public struct DetailPassAcceptanceDecision: Sendable, Equatable {
    public let allowed: Bool
    public let metadata: CapturePassMetadata
    public let reasons: [String]
    public init(snapshot: OrbitCoverageSnapshot, policy: DetailPassPolicy, quality: QualityDecision, framing: FramingMetric, poseBinding: PoseCaptureBinding?, duplicateDecision: DuplicateDecision?) {
        var reasons: [String] = []
        if poseBinding?.aligned.status != "available" || poseBinding?.aligned.sample == nil { reasons.append("pose_evidence_unavailable") }
        if !quality.isAcceptable { reasons.append(contentsOf: quality.reasons) }
        if framing.band != .acceptable || (framing.objectFraction ?? 0) < policy.minimumFramingFraction { reasons.append("detail_framing_unacceptable") }
        if duplicateDecision == nil { reasons.append("duplicate_evidence_unavailable") }
        else if duplicateDecision?.isDuplicate == true { reasons.append(duplicateDecision?.reasonCode ?? "near_duplicate_candidate") }
        self.allowed = reasons.isEmpty
        self.reasons = reasons
        self.metadata = CapturePassMetadata(passID: policy.passID, required: policy.required, evidenceStatus: reasons.isEmpty ? "accepted" : (reasons.contains("pose_evidence_unavailable") ? "pose_evidence_unavailable" : "rejected"))
    }
}

public struct BasePassAvailability: Codable, Sendable, Equatable {
    public let physicallyFeasible: Bool
    public let reasonCode: String
    public let operatorSkipped: Bool
    public init(physicallyFeasible: Bool, reasonCode: String, operatorSkipped: Bool = false) { self.physicallyFeasible = physicallyFeasible; self.reasonCode = reasonCode; self.operatorSkipped = operatorSkipped }
    private enum CodingKeys: String, CodingKey { case physicallyFeasible, reasonCode, operatorSkipped }
    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        physicallyFeasible = try container.decode(Bool.self, forKey: .physicallyFeasible)
        reasonCode = try container.decode(String.self, forKey: .reasonCode)
        operatorSkipped = try container.decodeIfPresent(Bool.self, forKey: .operatorSkipped) ?? false
    }
}

public struct BasePassEvaluation: Codable, Sendable, Equatable {
    public let metadata: CapturePassMetadata
    public let status: String
    public let capturedSectorCount: Int
    public let guidance: [String]
    public init(snapshot: OrbitCoverageSnapshot, availability: BasePassAvailability, minimumSectorCount: Int = 2) {
        let count = snapshot.capturedSectors.filter { $0.ringID == CapturePassID.base.rawValue }.count
        capturedSectorCount = count
        if availability.operatorSkipped { status = "skipped"; guidance = [availability.reasonCode] }
        else if !availability.physicallyFeasible { status = "unavailable"; guidance = [availability.reasonCode] }
        else if count >= minimumSectorCount { status = "complete"; guidance = [] }
        else { status = "incomplete"; guidance = ["Capture more base sectors without unsafe handling"] }
        metadata = CapturePassMetadata(passID: .base, required: availability.physicallyFeasible && !availability.operatorSkipped, evidenceStatus: status)
    }
    public var isComplete: Bool { status == "complete" }
}

public struct BasePassAcceptanceDecision: Sendable, Equatable {
    public let allowed: Bool
    public let reasons: [String]
    public let evaluation: BasePassEvaluation
    public init(snapshot: OrbitCoverageSnapshot, availability: BasePassAvailability, quality: QualityDecision, poseBinding: PoseCaptureBinding?, duplicateDecision: DuplicateDecision?) {
        var reasons: [String] = []
        if availability.operatorSkipped { reasons.append(availability.reasonCode) }
        else if !availability.physicallyFeasible { reasons.append(availability.reasonCode) }
        if poseBinding?.aligned.status != "available" || poseBinding?.aligned.sample == nil { reasons.append("pose_evidence_unavailable") }
        if !quality.isAcceptable { reasons.append(contentsOf: quality.reasons) }
        if duplicateDecision == nil { reasons.append("duplicate_evidence_unavailable") }
        else if duplicateDecision?.isDuplicate == true { reasons.append(duplicateDecision?.reasonCode ?? "near_duplicate_candidate") }
        self.allowed = reasons.isEmpty
        self.reasons = reasons
        self.evaluation = BasePassEvaluation(snapshot: snapshot, availability: availability)
    }
}

public enum CompletionEvidenceStatus: String, Codable, Sendable, Equatable { case complete, incomplete, unavailable, skipped }

public struct M04QualityGuidanceState: Codable, Sendable, Equatable {
    public let presetID: PackagingPresetID
    public let consecutiveHighlightBlocks: Int
    public let triggerThreshold: Int
    public let guidanceActive: Bool
    public let guidance: [String]
    public init(presetID: PackagingPresetID, consecutiveHighlightBlocks: Int, triggerThreshold: Int = 3, guidanceActive: Bool, guidance: [String]) {
        self.presetID = presetID
        self.consecutiveHighlightBlocks = max(0, consecutiveHighlightBlocks)
        self.triggerThreshold = max(1, triggerThreshold)
        self.guidanceActive = guidanceActive
        self.guidance = guidance
    }
}

public struct CompletionDiagnostics: Codable, Sendable, Equatable {
    public let score: Double
    public let status: CompletionEvidenceStatus
    public let mandatoryMissingAreas: [String]
    public let optionalUnavailableAreas: [String]
    public let guidance: [String]
    public init(rings: RingCoverageEvaluation, detailPasses: [DetailPassEvaluation] = [], base: BasePassEvaluation? = nil, additionalMandatoryMissingAreas: [String] = [], additionalMandatoryAreaCount: Int = 0) {
        let requiredRingCount = rings.statuses.filter { $0.missing || $0.minimumSectorCount > 0 }.count
        let completeRingCount = rings.statuses.filter { !$0.missing }.count
        let requiredDetails = detailPasses.filter { $0.metadata.required }
        let completeDetails = requiredDetails.filter(\.isComplete).count
        let requiredBase = base?.metadata.required == true
        let completeBase = requiredBase && base?.isComplete == true ? 1 : 0
        let additionalRequired = max(additionalMandatoryAreaCount, additionalMandatoryMissingAreas.count)
        let additionalComplete = max(0, additionalRequired - additionalMandatoryMissingAreas.count)
        let denominator = max(1, requiredRingCount + requiredDetails.count + (requiredBase ? 1 : 0) + additionalRequired)
        score = Double(completeRingCount + completeDetails + completeBase + additionalComplete) / Double(denominator)
        var missingAreas = rings.missingRingIDs + requiredDetails.filter { !$0.isComplete }.map { $0.metadata.passID.rawValue } + additionalMandatoryMissingAreas
        if requiredBase, base?.isComplete != true { missingAreas.append(CapturePassID.base.rawValue) }
        mandatoryMissingAreas = missingAreas
        optionalUnavailableAreas = (base?.status == "unavailable" || base?.status == "skipped") ? [CapturePassID.base.rawValue] : []
        let optionalGuidance: [String]
        if base?.status == "skipped" {
            optionalGuidance = ["Optional \(CapturePassID.base.rawValue) pass skipped; completion is not claimed"]
        } else {
            optionalGuidance = optionalUnavailableAreas.map { "Optional \($0) pass unavailable; completion is not claimed" }
        }
        guidance = mandatoryMissingAreas.map { "Capture missing \($0) coverage" } + optionalGuidance
        let hasCompletionEvidence = !rings.statuses.isEmpty || !requiredDetails.isEmpty || base != nil
        if !mandatoryMissingAreas.isEmpty { status = .incomplete }
        else if base?.status == "skipped" { status = .skipped }
        else if base?.status == "unavailable" { status = .unavailable }
        else { status = hasCompletionEvidence ? .complete : .unavailable }
    }
}

public struct ManualCaptureInput: Sendable, Equatable {
    public let automaticDecision: AutoCaptureDecision
    public let quality: QualityDecision
    public let admission: CaptureAdmissionController
    public let cameraReady: Bool
    public let sessionReady: Bool
    public let sourceIntegrityReady: Bool
    public let metadataReady: Bool
    public let poseEvidenceReady: Bool
    public init(automaticDecision: AutoCaptureDecision, quality: QualityDecision, admission: CaptureAdmissionController, cameraReady: Bool, sessionReady: Bool, sourceIntegrityReady: Bool, metadataReady: Bool, poseEvidenceReady: Bool) { self.automaticDecision = automaticDecision; self.quality = quality; self.admission = admission; self.cameraReady = cameraReady; self.sessionReady = sessionReady; self.sourceIntegrityReady = sourceIntegrityReady; self.metadataReady = metadataReady; self.poseEvidenceReady = poseEvidenceReady }
}

public struct ManualCaptureDecision: Sendable, Equatable {
    public let allowed: Bool
    public let warnings: [String]
    public let blockingReasons: [String]
    public init(allowed: Bool, warnings: [String], blockingReasons: [String]) { self.allowed = allowed; self.warnings = warnings; self.blockingReasons = blockingReasons }
}

public struct ManualCaptureAudit: Codable, Sendable, Equatable {
    public let allowed: Bool
    public let warnings: [String]
    public let blockingReasons: [String]
    public init(decision: ManualCaptureDecision) { self.allowed = decision.allowed; self.warnings = decision.warnings; self.blockingReasons = decision.blockingReasons }
}

public enum ManualCaptureCoordinator {
    public static func evaluate(_ input: ManualCaptureInput) -> ManualCaptureDecision {
        var blocks: [String] = []
        if !input.admission.allowsCapture { blocks.append("health_hard_stop") }
        if !input.cameraReady { blocks.append("camera_not_ready") }
        if !input.sessionReady { blocks.append("session_not_ready") }
        if !input.sourceIntegrityReady { blocks.append("source_integrity_unavailable") }
        if !input.metadataReady { blocks.append("metadata_unavailable") }
        if !input.poseEvidenceReady { blocks.append("pose_evidence_unavailable") }
        var warnings = input.quality.warnings + input.quality.reasons
        if !input.automaticDecision.allowed { warnings.append(contentsOf: input.automaticDecision.reasons) }
        warnings.append("manual_capture_override")
        var seen = Set<String>(); warnings = warnings.filter { seen.insert($0).inserted }
        return ManualCaptureDecision(allowed: blocks.isEmpty, warnings: warnings, blockingReasons: blocks)
    }
}

public enum PackagingPresetID: String, Codable, Sendable, Equatable, CaseIterable { case matteHDPE = "matte_hdpe", glossyPET = "glossy_pet", transparent, asymmetricJerrycan = "asymmetric_jerrycan", closureCap = "closure_cap", turntable }

public struct QualityPolicyConfiguration: Codable, Sendable, Equatable {
    public let sharpness: SharpnessThresholds
    public let highlight: ClippingThresholds
    public let shadow: ClippingThresholds
    public let framing: FramingThresholds
    public let background: BackgroundComplexityThresholds
    public init(sharpness: SharpnessThresholds = .provisional, highlight: ClippingThresholds = .highlightProvisional, shadow: ClippingThresholds = .shadowProvisional, framing: FramingThresholds = .provisional, background: BackgroundComplexityThresholds = .provisional) { self.sharpness = sharpness; self.highlight = highlight; self.shadow = shadow; self.framing = framing; self.background = background }
}

public struct CoveragePolicyConfiguration: Codable, Sendable, Equatable {
    public let orbit: OrbitCoverageConfiguration
    public let ringRequirements: StandardBottleCoveragePolicy
    public let asymmetricCoverage: AsymmetricCoveragePolicy?
    public init(orbit: OrbitCoverageConfiguration = OrbitCoverageConfiguration(), ringRequirements: StandardBottleCoveragePolicy = .standard, asymmetricCoverage: AsymmetricCoveragePolicy? = nil) { self.orbit = orbit; self.ringRequirements = ringRequirements; self.asymmetricCoverage = asymmetricCoverage }
}

public struct PackagingPreset: Codable, Sendable, Equatable, Identifiable {
    public let id: PackagingPresetID
    public let version: String
    public let displayName: String
    public let quality: QualityPolicyConfiguration
    public let coverage: CoveragePolicyConfiguration
    public let lightingGuidance: [String]
    public let preparationGuidance: [String]
    public let requiresPreparationAcknowledgement: Bool
    public let supportedLensRule: String
    public init(id: PackagingPresetID, version: String, displayName: String, quality: QualityPolicyConfiguration, coverage: CoveragePolicyConfiguration, lightingGuidance: [String], preparationGuidance: [String], requiresPreparationAcknowledgement: Bool, supportedLensRule: String = "selected_rear_main_wide_only") { self.id = id; self.version = version; self.displayName = displayName; self.quality = quality; self.coverage = coverage; self.lightingGuidance = lightingGuidance; self.preparationGuidance = preparationGuidance; self.requiresPreparationAcknowledgement = requiresPreparationAcknowledgement; self.supportedLensRule = supportedLensRule }
}

public enum PackagingPresetCatalog {
    public static let matteHDPE = PackagingPreset(id: .matteHDPE, version: "1.0.0", displayName: "Matte / HDPE", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(strictOrder: true)), lightingGuidance: ["Use broad diffuse lighting.", "Keep exposure stable and avoid hard shadows."], preparationGuidance: ["Use a clean matte or simple background.", "Keep the package dry and free of loose labels."], requiresPreparationAcknowledgement: false)
    public static let glossyPET = PackagingPreset(id: .glossyPET, version: "1.0.0", displayName: "Glossy / PET", quality: QualityPolicyConfiguration(highlight: ClippingThresholds(luminanceCutoff: 0.98, toleratedFraction: 0.005, warningFraction: 0.025, rejectFraction: 0.12)), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(strictOrder: true)), lightingGuidance: ["Use large diffuse sources and avoid direct reflections.", "Reframe if highlights spread across the package."], preparationGuidance: ["Keep the glossy surface clean.", "Use a simple non-reflective background."], requiresPreparationAcknowledgement: false)
    public static let transparent = PackagingPreset(id: .transparent, version: "1.0.0", displayName: "Transparent", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(strictOrder: true)), lightingGuidance: ["Use diffuse lighting and avoid transparent-surface reflections."], preparationGuidance: ["Photogrammetry may fail without temporary matte treatment, textured inserts or background preparation."], requiresPreparationAcknowledgement: true)
    public static let asymmetricJerrycan = PackagingPreset(id: .asymmetricJerrycan, version: "1.0.0", displayName: "Asymmetric / Jerrycan", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(strictOrder: true), asymmetricCoverage: AsymmetricCoveragePolicy()), lightingGuidance: ["Use even diffuse lighting across front, back and handle regions."], preparationGuidance: ["Keep the handle unobstructed and capture front/back/side regions."], requiresPreparationAcknowledgement: false)
    public static let closureCap = PackagingPreset(id: .closureCap, version: "1.0.0", displayName: "Closure / Cap", quality: QualityPolicyConfiguration(framing: FramingThresholds(minimumObjectFraction: 0.14, maximumObjectFraction: 0.65, minimumMargin: 0.05)), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(azimuthBinCount: 8, rings: [CoverageRingDefinition(id: "closure", minimumElevation: 10, maximumElevation: 55)]), ringRequirements: StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "closure", minimumSectorCount: 8)])), lightingGuidance: ["Use even diffuse lighting over threads, pump or cap details."], preparationGuidance: ["Move to a safe working distance and keep the cap centered without edge cropping."], requiresPreparationAcknowledgement: false)
    public static let turntable = PackagingPreset(id: .turntable, version: "1.0.0", displayName: "Turntable", quality: QualityPolicyConfiguration(), coverage: CoveragePolicyConfiguration(orbit: OrbitCoverageConfiguration(azimuthBinCount: 24, rings: [CoverageRingDefinition(id: "lower", minimumElevation: -35, maximumElevation: -10, required: false), CoverageRingDefinition(id: "middle", minimumElevation: -10, maximumElevation: 15), CoverageRingDefinition(id: "upper", minimumElevation: 15, maximumElevation: 40)]), ringRequirements: StandardBottleCoveragePolicy(requirements: [RingCoverageRequirement(ringID: "lower", minimumSectorCount: 4, required: false), RingCoverageRequirement(ringID: "middle", minimumSectorCount: 4), RingCoverageRequirement(ringID: "upper", minimumSectorCount: 4)])), lightingGuidance: ["Keep the camera and background static while the object rotates."], preparationGuidance: ["Use a stable turntable and record angle evidence for each frame."], requiresPreparationAcknowledgement: false)
    /// PL-0489 body interior (lid off, emptied): three steep rings looking into the opening,
    /// centred 60/70/80 deg above the object center, 16 wedges each, strict order like the
    /// outer orbit. Elevations from 85 deg up are out of range (wedges collapse at the pole).
    public static let interiorOrbit = OrbitCoverageConfiguration(azimuthBinCount: 16, rings: [CoverageRingDefinition(id: "h60", minimumElevation: 55, maximumElevation: 65), CoverageRingDefinition(id: "h70", minimumElevation: 65, maximumElevation: 75), CoverageRingDefinition(id: "h80", minimumElevation: 75, maximumElevation: 85)], strictOrder: true)
    /// The preset a scan of `role` uses: the chosen preset (matte when none), with the steep
    /// interior orbit for the body interior. Turntable keeps its own orbit (the wizard refuses
    /// a turntable interior scan).
    public static func preset(for id: PackagingPresetID?, role: ScanPartRole) -> PackagingPreset {
        let base = preset(for: id ?? .matteHDPE)
        guard role == .bodyInterior, base.id != .turntable else { return base }
        let rings = StandardBottleCoveragePolicy(requirements: interiorOrbit.rings.map { RingCoverageRequirement(ringID: $0.id, minimumSectorCount: interiorOrbit.azimuthBinCount) })
        return PackagingPreset(id: base.id, version: base.version, displayName: "\(base.displayName) · body interior", quality: base.quality, coverage: CoveragePolicyConfiguration(orbit: interiorOrbit, ringRequirements: rings), lightingGuidance: ["Light the inside evenly from above with diffuse light; avoid glare on the rim and the bottom."] + base.lightingGuidance, preparationGuidance: ["Take the lid off; the body must be empty, clean and dry inside."] + base.preparationGuidance, requiresPreparationAcknowledgement: base.requiresPreparationAcknowledgement, supportedLensRule: base.supportedLensRule)
    }
    public static func preset(for id: PackagingPresetID) -> PackagingPreset { switch id { case .glossyPET: return glossyPET; case .transparent: return transparent; case .asymmetricJerrycan: return asymmetricJerrycan; case .closureCap: return closureCap; case .turntable: return turntable; default: return matteHDPE } }
}

public enum CalibrationAvailability: String, Codable, Sendable, Equatable { case ownerVerified = "owner_verified", provisionalTestCalibrated = "provisional_test_calibrated", ownerRequired = "owner_required", unavailable }

public enum PreflightIssueSeverity: String, Codable, Sendable, Equatable { case blocker, warning, information }

public struct PreflightIssue: Codable, Sendable, Equatable, Identifiable {
    public let code: String
    public let severity: PreflightIssueSeverity
    public let message: String
    public var id: String { code }
    public init(code: String, severity: PreflightIssueSeverity, message: String) { self.code = code; self.severity = severity; self.message = message }
}

public struct ScanPreflightInput: Sendable, Equatable {
    public let preset: PackagingPreset
    public let admission: CaptureAdmissionController
    public let cameraReady: Bool
    public let sessionReady: Bool
    public let storageAvailable: Bool
    public let calibration: CalibrationAvailability
    public let preparationAcknowledged: Bool
    public let environmentGuidanceAcknowledged: Bool
    public let transparentTreatment: TransparentTreatmentMode
    public init(preset: PackagingPreset, admission: CaptureAdmissionController = CaptureAdmissionController(), cameraReady: Bool, sessionReady: Bool, storageAvailable: Bool, calibration: CalibrationAvailability, preparationAcknowledged: Bool, environmentGuidanceAcknowledged: Bool, transparentTreatment: TransparentTreatmentMode = .none) { self.preset = preset; self.admission = admission; self.cameraReady = cameraReady; self.sessionReady = sessionReady; self.storageAvailable = storageAvailable; self.calibration = calibration; self.preparationAcknowledged = preparationAcknowledged; self.environmentGuidanceAcknowledged = environmentGuidanceAcknowledged; self.transparentTreatment = transparentTreatment }
}

public struct ScanRuntimeReadiness: Sendable, Equatable {
    public let cameraReady: Bool
    public let sessionReady: Bool
    public let storageAvailable: Bool
    public let calibration: CalibrationAvailability
    public init(cameraReady: Bool, sessionReady: Bool, storageAvailable: Bool, calibration: CalibrationAvailability = .ownerRequired) { self.cameraReady = cameraReady; self.sessionReady = sessionReady; self.storageAvailable = storageAvailable; self.calibration = calibration }
    public static let unavailable = ScanRuntimeReadiness(cameraReady: false, sessionReady: false, storageAvailable: false, calibration: .ownerRequired)
}

public struct ScanPreflightResult: Codable, Sendable, Equatable {
    public let canStart: Bool
    public let issues: [PreflightIssue]
    public let calibration: CalibrationAvailability
    public let preparationAcknowledged: Bool
    public let environmentGuidanceAcknowledged: Bool
    public init(canStart: Bool, issues: [PreflightIssue], calibration: CalibrationAvailability, preparationAcknowledged: Bool, environmentGuidanceAcknowledged: Bool) { self.canStart = canStart; self.issues = issues; self.calibration = calibration; self.preparationAcknowledged = preparationAcknowledged; self.environmentGuidanceAcknowledged = environmentGuidanceAcknowledged }
}

public enum ScanSuitabilityPreflight {
    public static func evaluate(_ input: ScanPreflightInput) -> ScanPreflightResult {
        var issues: [PreflightIssue] = []
        if case .hardStop = input.admission.gate { issues.append(PreflightIssue(code: "health_hard_stop", severity: .blocker, message: "Device health does not admit capture.")) }
        else if case .warning = input.admission.gate { issues.append(PreflightIssue(code: "health_warning", severity: .warning, message: "Device health is degraded.")) }
        if !input.cameraReady { issues.append(PreflightIssue(code: "camera_unavailable", severity: .blocker, message: "The selected camera is unavailable.")) }
        if !input.sessionReady { issues.append(PreflightIssue(code: "session_unready", severity: .blocker, message: "The scan session is not ready.")) }
        if !input.storageAvailable { issues.append(PreflightIssue(code: "storage_unavailable", severity: .blocker, message: "Storage admission is unavailable.")) }
        if input.calibration != .ownerVerified { issues.append(PreflightIssue(code: "calibration_owner_required", severity: .warning, message: "Owner-verified physical calibration is unavailable; thresholds remain provisional.")) }
        if input.preset.requiresPreparationAcknowledgement && !input.preparationAcknowledged { issues.append(PreflightIssue(code: "preparation_acknowledgement_required", severity: .blocker, message: "Required preparation guidance has not been acknowledged.")) }
        if input.preset.id == .transparent && input.transparentTreatment == .none { issues.append(PreflightIssue(code: "transparent_treatment_required", severity: .blocker, message: "Select and perform a transparent-packaging preparation treatment, or do not start.")) }
        if !input.environmentGuidanceAcknowledged { issues.append(PreflightIssue(code: "environment_guidance_required", severity: .blocker, message: "Minimum lighting/background guidance has not been acknowledged.")) }
        else { issues.append(PreflightIssue(code: "environment_guidance_acknowledged", severity: .information, message: "Minimum lighting/background guidance is acknowledged.")) }
        if input.preset.id == .transparent { issues.append(PreflightIssue(code: "transparent_reconstruction_unproven", severity: .warning, message: "Transparent reconstruction reliability is not established.")) }
        let canStart = !issues.contains { $0.severity == .blocker }
        return ScanPreflightResult(canStart: canStart, issues: issues, calibration: input.calibration, preparationAcknowledged: input.preparationAcknowledged, environmentGuidanceAcknowledged: input.environmentGuidanceAcknowledged)
    }
}

public struct M04DetailPassResumeState: Codable, Sendable, Equatable {
    public let passID: CapturePassID
    public let policy: DetailPassPolicy
    public let coverage: OrbitCoverageSnapshot
    public let framing: FramingMetric
    public let evaluation: DetailPassEvaluation
    public init(passID: CapturePassID, policy: DetailPassPolicy, coverage: OrbitCoverageSnapshot, framing: FramingMetric, evaluation: DetailPassEvaluation) {
        self.passID = passID; self.policy = policy; self.coverage = coverage; self.framing = framing; self.evaluation = evaluation
    }
}

public struct M04ScanContext: Codable, Sendable, Equatable {
    public let preset: PackagingPreset
    public let preparationAcknowledged: Bool
    public let treatmentMode: String?
    public let preflight: ScanPreflightResult?
    public let basePass: BasePassEvaluation?
    public let completion: CompletionDiagnostics?
    public let qualityGuidance: M04QualityGuidanceState?
    public let asymmetricCoverage: AsymmetricCoverageEvaluation?
    public let turntableCoverage: TurntableCoverageSnapshot?
    public let orbitCoverage: OrbitCoverageSnapshot?
    public let detailPasses: [M04DetailPassResumeState]?
    /// Optional (absent in older contexts). Restored only inside the same AR world.
    public let objectCenter: ObjectCenter?
    /// Coverage measured in an earlier AR world (tracking reset, relaunch); kept for the record
    /// but never counted toward completion.
    public let previousWorldCoverage: OrbitCoverageSnapshot?
    public init(preset: PackagingPreset, preparationAcknowledged: Bool = false, treatmentMode: String? = nil, preflight: ScanPreflightResult? = nil, basePass: BasePassEvaluation? = nil, completion: CompletionDiagnostics? = nil, qualityGuidance: M04QualityGuidanceState? = nil, asymmetricCoverage: AsymmetricCoverageEvaluation? = nil, turntableCoverage: TurntableCoverageSnapshot? = nil, orbitCoverage: OrbitCoverageSnapshot? = nil, detailPasses: [M04DetailPassResumeState]? = nil, objectCenter: ObjectCenter? = nil, previousWorldCoverage: OrbitCoverageSnapshot? = nil) { self.preset = preset; self.preparationAcknowledged = preparationAcknowledged; self.treatmentMode = treatmentMode; self.preflight = preflight; self.basePass = basePass; self.completion = completion; self.qualityGuidance = qualityGuidance; self.asymmetricCoverage = asymmetricCoverage; self.turntableCoverage = turntableCoverage; self.orbitCoverage = orbitCoverage; self.detailPasses = detailPasses; self.objectCenter = objectCenter; self.previousWorldCoverage = previousWorldCoverage }
}

public extension SessionStorageLayout {
    var m04Context: URL { sessionRoot.appendingPathComponent("m04-context.json") }
}

public actor M04SessionContextStore {
    private let layout: SessionStorageLayout
    public init(layout: SessionStorageLayout) { self.layout = layout }
    public func persist(_ context: M04ScanContext) throws { let data = try JSONEncoder().encode(context); try FileManager.default.createDirectory(at: layout.sessionRoot, withIntermediateDirectories: true); try data.write(to: layout.m04Context, options: .atomic) }
    public func load() throws -> M04ScanContext { try JSONDecoder().decode(M04ScanContext.self, from: Data(contentsOf: layout.m04Context)) }
}

public enum TransparentTreatmentMode: String, Codable, Sendable, Equatable, CaseIterable { case none, temporaryMatte, texturedInsert, preparedBackground }

public struct TransparentPreparationEvaluation: Codable, Sendable, Equatable {
    public let warningCodes: [String]
    public let acknowledgementRequired: Bool
    public let acknowledged: Bool
    public let treatment: TransparentTreatmentMode
    public let suitability: String
    public init(acknowledged: Bool, treatment: TransparentTreatmentMode) { self.warningCodes = ["transparent_reconstruction_unproven", "transparent_preparation_required"]; self.acknowledgementRequired = true; self.acknowledged = acknowledged; self.treatment = treatment; self.suitability = "warning_only_not_physically_verified" }
    public var mayStart: Bool { acknowledged && treatment != .none }
}

public enum AsymmetricCoverageRegion: String, Codable, Sendable, Equatable, CaseIterable { case front, back, left, right, handle, shoulder }

public struct AsymmetricCoveragePolicy: Codable, Sendable, Equatable {
    public let requiredRegions: [AsymmetricCoverageRegion]
    public let minimumSectorsPerRegion: Int
    public init(requiredRegions: [AsymmetricCoverageRegion] = [.front, .back, .left, .right, .handle], minimumSectorsPerRegion: Int = 1) { self.requiredRegions = requiredRegions; self.minimumSectorsPerRegion = max(1, minimumSectorsPerRegion) }
}

public struct AsymmetricCoverageEvaluation: Codable, Sendable, Equatable {
    public let observedRegions: [AsymmetricCoverageRegion: Int]
    public let missingRegions: [AsymmetricCoverageRegion]
    public let isComplete: Bool
    public let guidance: [String]
    public init(observedRegions: [AsymmetricCoverageRegion: Int], policy: AsymmetricCoveragePolicy = AsymmetricCoveragePolicy()) { self.observedRegions = observedRegions; missingRegions = policy.requiredRegions.filter { (observedRegions[$0] ?? 0) < policy.minimumSectorsPerRegion }; isComplete = missingRegions.isEmpty; guidance = missingRegions.map { "Capture \($0.rawValue) region evidence" } }
}

public enum CoverageEvidenceSource: String, Codable, Sendable, Equatable { case arWorldPose = "ar_world_pose", turntableAngle = "turntable_angle" }

public struct TurntablePolicy: Codable, Sendable, Equatable {
    public let expectedAngleCount: Int
    public init(expectedAngleCount: Int = 24) { self.expectedAngleCount = max(1, expectedAngleCount) }
}

public struct TurntableObservation: Codable, Sendable, Equatable {
    public let captureID: String
    public let normalizedAngle: Double
    public let sectorIndex: Int
    public let source: CoverageEvidenceSource
    public let status: String
}

public struct TurntableCoverageSnapshot: Codable, Sendable, Equatable {
    public let policy: TurntablePolicy
    public let capturedSectorIndices: [Int]
    public let missingSectorIndices: [Int]
    public let repeatedCaptureIDs: [String]
    public let observations: [TurntableObservation]
    public let isComplete: Bool
}

public struct TurntableCoverageModel: Sendable, Equatable {
    public let policy: TurntablePolicy
    private var captured: Set<Int> = []
    private var repeats: [String] = []
    private var observations: [TurntableObservation] = []
    public init(policy: TurntablePolicy = TurntablePolicy()) { self.policy = policy }
    public init(snapshot: TurntableCoverageSnapshot) { self.policy = snapshot.policy; self.captured = Set(snapshot.capturedSectorIndices); self.repeats = snapshot.repeatedCaptureIDs; self.observations = snapshot.observations }
    public func sectorIndex(for angleDegrees: Double) -> Int {
        let normalized = (angleDegrees.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)
        return min(policy.expectedAngleCount - 1, Int((normalized / 360) * Double(policy.expectedAngleCount)))
    }
    public func isSectorCaptured(angleDegrees: Double) -> Bool { captured.contains(sectorIndex(for: angleDegrees)) }
    public mutating func observe(captureID: String, angleDegrees: Double) -> TurntableObservation {
        let normalized = (angleDegrees.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)
        let index = sectorIndex(for: angleDegrees)
        let status = captured.contains(index) ? "repeated_angle" : "captured"
        if captured.contains(index) { repeats.append(captureID) } else { captured.insert(index) }
        let observation = TurntableObservation(captureID: captureID, normalizedAngle: normalized, sectorIndex: index, source: .turntableAngle, status: status); observations.append(observation); return observation
    }
    public func snapshot() -> TurntableCoverageSnapshot { let missing = (0..<policy.expectedAngleCount).filter { !captured.contains($0) }; return TurntableCoverageSnapshot(policy: policy, capturedSectorIndices: captured.sorted(), missingSectorIndices: missing, repeatedCaptureIDs: repeats, observations: observations, isComplete: missing.isEmpty) }
}

public struct CaptureProtocolSection: Sendable, Equatable, Identifiable {
    public let title: String
    public let lines: [String]
    public var id: String { title }
    public init(title: String, lines: [String]) { self.title = title; self.lines = lines }
}

public struct CaptureProtocolViewModel: Sendable {
    public let preset: PackagingPreset
    public let sections: [CaptureProtocolSection]
    public private(set) var acknowledgementGiven: Bool
    public init(preset: PackagingPreset, acknowledgementGiven: Bool = false) { self.preset = preset; self.acknowledgementGiven = acknowledgementGiven; sections = [CaptureProtocolSection(title: "How to take the photos", lines: CaptureProtocolViewModel.methodLines(for: preset)), CaptureProtocolSection(title: "Lighting", lines: preset.lightingGuidance), CaptureProtocolSection(title: "Background and reflections", lines: preset.preparationGuidance), CaptureProtocolSection(title: "Handling and working distance", lines: ["Keep the package stable and centered.", "Use the supported main camera and preserve safe margins."])] }
    /// The capture method in plain words, derived from the preset's orbit configuration.
    public static func methodLines(for preset: PackagingPreset) -> [String] {
        let orbit = preset.coverage.orbit
        if preset.id == .turntable {
            return ["Put the package in the middle of the turntable and keep the phone still on a stand.", "Turn the package step by step and take one photo per step (\(orbit.azimuthBinCount) steps), recording each angle."]
        }
        let heights = orbit.rings.map { OrbitGuidance.heightName(ringID: $0.id) }.joined(separator: ", ")
        let step = 360 / Double(max(1, orbit.azimuthBinCount))
        let stepText = step == step.rounded() ? "\(Int(step))" : "\(step)"
        let spacing = orbit.rings.count > 1 ? " at \(orbit.rings.count) heights, \(Int((orbit.rings[1].minimumElevation - orbit.rings[0].minimumElevation).rounded()))° apart" : ""
        return [
            "Put the package on the A4 mat in the middle of a table, with room to walk all the way around it.",
            "After Start, aim the crosshair where the package touches the mat, check the package height, and tap Set object center.",
            "Walk around the package at \(orbit.rings.count == 1 ? "one height" : "\(orbit.rings.count) heights") (\(heights)), keeping the whole package in view.",
            "Take \(orbit.azimuthBinCount) photos per height (one every \(stepText)°)\(spacing) — \(orbit.azimuthBinCount * orbit.rings.count) photos.",
            "Go to the blue wedge on the dial, follow the instruction line, then tap Manual Capture.",
        ]
    }

    public var acknowledgementRequired: Bool { preset.requiresPreparationAcknowledgement }
    public var canContinue: Bool { !acknowledgementRequired || acknowledgementGiven }
    public mutating func acknowledgePreparation() { acknowledgementGiven = true }
}

public enum WalkDirection: String, Sendable, Equatable { case left, right }

/// One plain-language orbit instruction for the operator.
public enum OrbitGuidanceInstruction: Sendable, Equatable {
    case setObjectCenter
    case waitForTracking
    case complete
    case walk(WalkDirection, degrees: Int)
    case raise(toRingID: String)
    case lower(toRingID: String)
    case holdAndCapture
    case pointAtPackage

    public var text: String {
        switch self {
        case .setObjectCenter: return "Aim the crosshair where the package touches the table, check its height, then tap Set object center"
        case .waitForTracking: return "Hold the phone steady until tracking is ready"
        case .complete: return "All positions covered — finish the scan in History"
        case .walk(let direction, let degrees): return "Walk \(direction.rawValue) ~\(degrees)° around the package"
        case .raise(let ring): return ring == OrbitGuidance.highestRingHint ? "Raise the phone and look down at the package" : "Raise the phone to \(OrbitGuidance.heightName(ringID: ring))"
        case .lower(let ring): return "Lower the phone to \(OrbitGuidance.heightName(ringID: ring))"
        case .holdAndCapture: return "Hold here — tap Manual Capture"
        case .pointAtPackage: return "Point the camera at the package — keep it in the middle of the screen"
        }
    }
}

public struct StrictOrderStep: Sendable, Equatable {
    public let ringID: String
    /// Nil while `ringID` has no photo yet: any of its wedges may start it.
    public let next: CoverageSector?
    public let lastCaptured: CoverageSector?
}

/// Pure orbit guidance: where the camera is relative to the object and what to do next.
/// Azimuth increases clockwise seen from above (CoveragePoseMapper: atan2(x, -z)); for an
/// operator facing the package, moving to a larger azimuth is walking to their left.
public enum OrbitGuidance {
    static let highestRingHint = "h50"

    public static func heightName(ringID: String) -> String {
        switch ringID {
        case "h10": return "10° above (side view)"
        case "h20": return "20° above"
        case "h30": return "30° above"
        case "h40": return "40° above"
        case "h50": return "50° above (looking down)"
        case "h60": return "60° above (into the opening)"
        case "h70": return "70° above"
        case "h80": return "80° above (straight into the opening)"
        default: return ringID
        }
    }

    /// Short ring label for chips, toasts and coverage lists: "h10" -> "10°"; other ring ids
    /// (closure, middle, ...) unchanged.
    public static func shortName(ringID: String) -> String {
        guard ringID.hasPrefix("h"), let degrees = Int(ringID.dropFirst()) else { return ringID }
        return "\(degrees)°"
    }

    /// Index of the ring containing `elevation`; -1 below all rings, rings.count above.
    public static func ringPosition(elevation: Double, configuration: OrbitCoverageConfiguration) -> Int {
        if let index = configuration.rings.firstIndex(where: { elevation >= $0.minimumElevation && elevation < $0.maximumElevation }) { return index }
        let lowest = configuration.rings.map(\.minimumElevation).min() ?? 0
        return elevation < lowest ? -1 : configuration.rings.count
    }

    public static func wedgeCenter(azimuthIndex: Int, configuration: OrbitCoverageConfiguration) -> Double {
        (Double(azimuthIndex) + 0.5) * 360 / Double(configuration.azimuthBinCount)
    }

    /// Egocentric dial: screen angle (degrees clockwise from the top, y down) at which an
    /// azimuth is drawn so the operator's current azimuth sits at the bottom (180) and the
    /// package is in the middle. Walking left (larger azimuth) then moves clockwise from the
    /// bottom, i.e. toward screen-left. Without a live position azimuth 0 is at the bottom.
    public static func dialScreenAngle(azimuth: Double, current: Double?) -> Double {
        let angle = (azimuth - (current ?? 0) + 180).truncatingRemainder(dividingBy: 360)
        return angle < 0 ? angle + 360 : angle
    }

    /// Unit vector for a dial screen angle in screen coordinates (x right, y down).
    public static func dialUnitVector(screenAngle: Double) -> (x: Double, y: Double) {
        let radians = screenAngle * Double.pi / 180
        return (sin(radians), -cos(radians))
    }

    /// Signed shortest turn from `from` to `to` in degrees, in (-180, 180].
    public static func signedDelta(from: Double, to: Double) -> Double {
        var delta = (to - from).truncatingRemainder(dividingBy: 360)
        if delta > 180 { delta -= 360 }
        if delta <= -180 { delta += 360 }
        return delta
    }

    /// Next sector to capture: the nearest missing wedge on the operator's current ring,
    /// otherwise the nearest ring that still has missing wedges. Without a position the
    /// first missing sector (configuration order) is returned.
    public static func nextTarget(snapshot: OrbitCoverageSnapshot, current: CoveragePoseObservation?) -> CoverageSector? {
        if snapshot.configuration.strictOrder {
            guard let step = strictOrderStep(snapshot: snapshot) else { return nil }
            if let next = step.next { return next }
            // Ring not started yet: begin at the wedge nearest the operator's azimuth.
            let ringMissing = snapshot.missingSectors.filter { $0.ringID == step.ringID }
            guard let azimuth = current?.azimuthDegrees else { return ringMissing.first }
            return ringMissing.min { abs(signedDelta(from: azimuth, to: wedgeCenter(azimuthIndex: $0.azimuthIndex, configuration: snapshot.configuration))) < abs(signedDelta(from: azimuth, to: wedgeCenter(azimuthIndex: $1.azimuthIndex, configuration: snapshot.configuration))) }
        }
        let missing = snapshot.missingSectors
        guard let current, let azimuth = current.azimuthDegrees, let elevation = current.elevationDegrees else { return missing.first }
        let configuration = snapshot.configuration
        let ringIndex = ringPosition(elevation: elevation, configuration: configuration)
        func ringDistance(_ sector: CoverageSector) -> Int { abs((configuration.rings.firstIndex { $0.id == sector.ringID } ?? 0) - ringIndex) }
        func turn(_ sector: CoverageSector) -> Double { abs(signedDelta(from: azimuth, to: wedgeCenter(azimuthIndex: sector.azimuthIndex, configuration: configuration))) }
        return missing.min { lhs, rhs in
            let left = (ringDistance(lhs), turn(lhs)), right = (ringDistance(rhs), turn(rhs))
            return left.0 != right.0 ? left.0 < right.0 : left.1 < right.1
        }
    }

    /// Strict order position: the first ring (configuration order) with missing wedges; within
    /// it the first accepted photo fixes the start wedge and photos follow increasing azimuth
    /// index (walking left), wrapping. Nil when the order is not strict or coverage is complete.
    public static func strictOrderStep(snapshot: OrbitCoverageSnapshot) -> StrictOrderStep? {
        let configuration = snapshot.configuration
        guard configuration.strictOrder, let ring = configuration.rings.first(where: { ring in snapshot.missingSectors.contains { $0.ringID == ring.id } }) else { return nil }
        let accepted = snapshot.observations.compactMap { $0.status == "available" ? $0.sector : nil }
        guard let start = accepted.first(where: { $0.ringID == ring.id }) else { return StrictOrderStep(ringID: ring.id, next: nil, lastCaptured: accepted.last) }
        let count = configuration.azimuthBinCount
        let next = (0..<count).map { CoverageSector(ringID: ring.id, azimuthIndex: (start.azimuthIndex + $0) % count) }.first { !snapshot.capturedSectors.contains($0) }
        return StrictOrderStep(ringID: ring.id, next: next, lastCaptured: accepted.last)
    }

    /// Whether a photo of `sector` keeps the strict order: the next wedge, any wedge of a ring
    /// not started yet, or a retake of the last captured wedge (not counted twice). Always
    /// true when the order is not strict.
    public static func allowsInOrder(_ sector: CoverageSector?, snapshot: OrbitCoverageSnapshot) -> Bool {
        guard snapshot.configuration.strictOrder else { return true }
        guard let sector else { return false }
        guard let step = strictOrderStep(snapshot: snapshot) else { return snapshot.capturedSectors.contains(sector) }
        if sector == step.lastCaptured { return true }
        guard let next = step.next else { return sector.ringID == step.ringID }
        return sector == next
    }

    /// Half-angle of the cone around the camera's viewing direction in which the object
    /// center counts as "in view" (about the half-width of the portrait wide-camera image).
    public static let maximumViewAngleDegrees = 25.0

    /// Angle in degrees between the camera's viewing direction and the direction to the
    /// object center; nil without a usable pose. ARKit cameras look along -Z of the camera
    /// frame; `transform` is row-major (translation at 3, 7, 11; Z axis at 2, 6, 10).
    public static func viewAngleToCenter(pose: PoseSample?, center: [Double]) -> Double? {
        guard let pose, pose.hasValidTransform, pose.transform.count == 16, center.count == 3, center.allSatisfy(\.isFinite) else { return nil }
        let m = pose.transform
        let forward = [-m[2], -m[6], -m[10]]
        let toCenter = [center[0] - m[3], center[1] - m[7], center[2] - m[11]]
        let forwardLength = sqrt(forward.reduce(0) { $0 + $1 * $1 }), centerLength = sqrt(toCenter.reduce(0) { $0 + $1 * $1 })
        guard forwardLength > 1e-9, centerLength > 1e-9 else { return nil }
        let cosine = zip(forward, toCenter).reduce(0) { $0 + $1.0 * $1.1 } / (forwardLength * centerLength)
        return acos(max(-1, min(1, cosine))) * 180 / Double.pi
    }

    public static func instruction(current: CoveragePoseObservation?, target: CoverageSector?, configuration: OrbitCoverageConfiguration, centerSet: Bool, viewAngle: Double? = nil) -> OrbitGuidanceInstruction {
        guard centerSet else { return .setObjectCenter }
        guard let target else { return .complete }
        guard let current, let azimuth = current.azimuthDegrees, let elevation = current.elevationDegrees else { return .waitForTracking }
        if let viewAngle, viewAngle > maximumViewAngleDegrees { return .pointAtPackage }
        if current.sector == target { return .holdAndCapture }
        let targetRing = configuration.rings.firstIndex { $0.id == target.ringID } ?? 0
        let currentRing = ringPosition(elevation: elevation, configuration: configuration)
        if currentRing < targetRing { return .raise(toRingID: target.ringID) }
        if currentRing > targetRing { return .lower(toRingID: target.ringID) }
        let delta = signedDelta(from: azimuth, to: wedgeCenter(azimuthIndex: target.azimuthIndex, configuration: configuration))
        let degrees = max(5, Int((abs(delta) / 5).rounded()) * 5)
        return .walk(delta > 0 ? .left : .right, degrees: degrees)
    }
}

/// One on-screen capture confirmation; the id distinguishes repeated identical texts.
public struct CaptureToastMessage: Sendable, Equatable {
    public let id: UUID
    public let text: String
    public init(text: String, id: UUID = UUID()) { self.id = id; self.text = text }
}

/// Text of the 2 s confirmation shown after a manual capture attempt.
public enum CaptureToast {
    public static func text(decision: ManualCaptureDecision, saved: Bool, observation: CoveragePoseObservation?, newlyCovered: Bool, capturedCount: Int, totalCount: Int, blockHint: String? = nil, orbit: Bool = true) -> String {
        guard decision.allowed else { return "Not saved: \(blockHint ?? decision.blockingReasons.first ?? "capture_failed")" }
        guard saved else { return "Not saved: the camera did not return a photo — try again" }
        guard orbit else { return "Saved — record the turntable angle for this photo" }
        guard let sector = observation?.sector, observation?.status == "available" else {
            return "Saved, but the position is unknown (\(observation?.status ?? "pose_unavailable")) — set the object center and keep tracking steady"
        }
        guard newlyCovered else { return "Saved, but this wedge was already covered — go to the blue wedge" }
        return "Saved: \(OrbitGuidance.shortName(ringID: sector.ringID)) ring, wedge \(sector.azimuthIndex + 1) (\(capturedCount)/\(totalCount))"
    }
}

#if canImport(SwiftUI)
public struct CaptureProtocolView: View {
    public let preset: PackagingPreset
    public let onContinue: (Bool) -> Void
    @State private var acknowledged: Bool
    public init(preset: PackagingPreset, onContinue: @escaping (Bool) -> Void) { self.preset = preset; self.onContinue = onContinue; _acknowledged = State(initialValue: !preset.requiresPreparationAcknowledgement) }
    public var body: some View {
        Form {
            Text(preset.displayName).font(.headline)
            ForEach(CaptureProtocolViewModel(preset: preset).sections) { section in Section(section.title) { ForEach(section.lines, id: \.self) { Text($0) } } }
            if preset.requiresPreparationAcknowledgement { Toggle("I understand the preparation warnings", isOn: $acknowledged) }
            Button("Continue") { onContinue(acknowledged) }.disabled(preset.requiresPreparationAcknowledgement && !acknowledged)
        }.navigationTitle("Capture protocol")
    }
}
#endif

#if canImport(SwiftUI)
public struct CoverageGridView: View {
    public let model: CoverageViewModel
    public init(model: CoverageViewModel) { self.model = model }
    public var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.statusText).accessibilityAddTraits(.isHeader)
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 90))], spacing: 6) {
                ForEach(model.items) { item in
                    Text(item.label).font(.caption2).padding(6).frame(maxWidth: .infinity).background(color(for: item.status).opacity(0.2)).clipShape(RoundedRectangle(cornerRadius: 6)).accessibilityLabel(item.label)
                }
            }
        }.accessibilityElement(children: .contain).accessibilityLabel(model.accessibilityText)
    }
    private func color(for status: CoverageDisplayStatus) -> Color {
        switch status { case .captured: return .green; case .targeted: return .blue; case .missing: return .orange; case .unavailable: return .gray }
    }
}

/// Egocentric top-down orbit dial: the package in the middle, the operator's own position
/// always at the bottom, one wedge per azimuth bin of the shown ring (captured green,
/// target blue), the live camera position as a white dot, and a
/// height ladder (high at the top) marking the current and target ring.
public struct OrbitGuidanceDial: View {
    public let snapshot: OrbitCoverageSnapshot
    public let target: CoverageSector?
    public let current: CoveragePoseObservation?
    public init(snapshot: OrbitCoverageSnapshot, target: CoverageSector?, current: CoveragePoseObservation?) { self.snapshot = snapshot; self.target = target; self.current = current }

    private var shownRingID: String? { target?.ringID ?? current?.sector?.ringID ?? snapshot.configuration.rings.first?.id }

    public var body: some View {
        HStack(spacing: 10) {
            Canvas { [snapshot = self.snapshot, target = self.target, current = self.current, shownRingID = self.shownRingID] context, size in
                let bins = snapshot.configuration.azimuthBinCount
                let middle = CGPoint(x: size.width / 2, y: size.height / 2)
                let outer = min(size.width, size.height) / 2 - 6
                let inner = outer * 0.35
                // Rotated so the operator's current azimuth is at the bottom (OrbitGuidance.dialScreenAngle).
                let currentAzimuth = current?.azimuthDegrees
                func point(_ degrees: Double, _ radius: CGFloat) -> CGPoint {
                    let unit = OrbitGuidance.dialUnitVector(screenAngle: OrbitGuidance.dialScreenAngle(azimuth: degrees, current: currentAzimuth))
                    return CGPoint(x: middle.x + radius * CGFloat(unit.x), y: middle.y + radius * CGFloat(unit.y))
                }
                for index in 0..<bins {
                    let start = Double(index) * 360 / Double(bins), end = Double(index + 1) * 360 / Double(bins)
                    var wedge = Path()
                    let steps = 8
                    wedge.move(to: point(start, inner))
                    for step in 0...steps { wedge.addLine(to: point(start + (end - start) * Double(step) / Double(steps), outer)) }
                    for step in stride(from: steps, through: 0, by: -1) { wedge.addLine(to: point(start + (end - start) * Double(step) / Double(steps), inner)) }
                    wedge.closeSubpath()
                    let sector = CoverageSector(ringID: shownRingID ?? "", azimuthIndex: index)
                    let fill: Color = snapshot.capturedSectors.contains(sector) ? .green : (sector == target ? .blue : .gray.opacity(0.35))
                    context.fill(wedge, with: .color(fill))
                    context.stroke(wedge, with: .color(.white.opacity(0.6)), lineWidth: 1)
                }
                context.fill(Path(ellipseIn: CGRect(x: middle.x - inner * 0.5, y: middle.y - inner * 0.5, width: inner, height: inner)), with: .color(.orange))
                if let azimuth = current?.azimuthDegrees {
                    let dot = point(azimuth, outer + 1)
                    context.fill(Path(ellipseIn: CGRect(x: dot.x - 6, y: dot.y - 6, width: 12, height: 12)), with: .color(.white))
                    context.stroke(Path(ellipseIn: CGRect(x: dot.x - 6, y: dot.y - 6, width: 12, height: 12)), with: .color(.black), lineWidth: 2)
                }
            }
            .frame(width: 100, height: 100)
            .accessibilityLabel("Orbit dial")
            // Five height chips must fit beside the 100 pt dial.
            VStack(spacing: 2) {
                ForEach(Array(snapshot.configuration.rings.reversed())) { ring in
                    let isTarget = ring.id == target?.ringID
                    let isCurrent = ring.id == current?.sector?.ringID
                    // Minimum (not fixed) size: the label grows with Dynamic Type instead of clipping.
                    Text(OrbitGuidance.shortName(ringID: ring.id))
                        .font(.caption2.weight(isTarget ? .bold : .regular))
                        .lineLimit(1).minimumScaleFactor(0.7)
                        .padding(.horizontal, 4)
                        .frame(minWidth: 58, minHeight: 17)
                        .background((isTarget ? Color.blue : Color.gray.opacity(0.35)), in: RoundedRectangle(cornerRadius: 5))
                        .overlay(RoundedRectangle(cornerRadius: 5).stroke(isCurrent ? Color.white : Color.clear, lineWidth: 2))
                        // Optional rings (e.g. lower) are dimmed: they never block completion.
                        .opacity(ring.required ? 1 : 0.45)
                        .accessibilityLabel(ring.required ? OrbitGuidance.heightName(ringID: ring.id) : "\(OrbitGuidance.heightName(ringID: ring.id)), optional")
                }
            }
            .accessibilityLabel("Height: target \(target.map { OrbitGuidance.heightName(ringID: $0.ringID) } ?? "none"), current \((current?.sector).map { OrbitGuidance.heightName(ringID: $0.ringID) } ?? "unknown")")
        }
        .foregroundStyle(.white)
    }
}
#endif
