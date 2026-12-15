import Foundation
#if canImport(ImageIO)
import ImageIO
#endif

public enum CaptureModeID: String, Codable, Sendable, CaseIterable { case freehand, guidedOrbit = "guided_orbit", turntable }
public enum PackageType: String, Codable, Sendable, CaseIterable { case bottle, jar, jerrycan, tube, sachet, other }
/// PL-0482: which part a scan shows. Written to the manifest as top-level `part_role`
/// (schemas/packscan/manifest.schema.json), omitted for `assembled` because that is what an
/// absent key means and older Studio builds reject unknown manifest keys.
public enum ScanPartRole: String, Codable, Sendable, CaseIterable {
    case closure, closureFlipped = "closure_flipped", body, bodyFlipped = "body_flipped", assembled, assembledFlipped = "assembled_flipped", bodyInterior = "body_interior"
    public var displayName: String {
        switch self {
        case .closure: return "Closure"
        case .closureFlipped: return "Closure upside down"
        case .body: return "Body (lid off)"
        case .bodyFlipped: return "Body upside down"
        case .assembled: return "Assembled (lid on)"
        case .assembledFlipped: return "Assembled upside down"
        case .bodyInterior: return "Body interior"
        }
    }
    /// The six outer scans (each part upright and upside down) a hole-free model needs;
    /// the interior scan (PL-0489) is extra.
    public static let outerScans: [ScanPartRole] = [.closure, .closureFlipped, .body, .bodyFlipped, .assembled, .assembledFlipped]
    public static func missingOuterScans(present: Set<ScanPartRole>) -> [ScanPartRole] { outerScans.filter { !present.contains($0) } }
}
public struct NewScanDraft: Codable, Sendable, Equatable {
    public let sessionID: String
    public let packageName: String
    public let packageType: PackageType
    public let captureMode: CaptureModeID
    public let notes: String
    public let createdAt: Date
    public let presetID: PackagingPresetID?
    public let preflight: ScanPreflightResult?
    public let treatmentMode: TransparentTreatmentMode?
    /// Nil in sessions created before scan roles existed; read through `role`.
    public let partRole: ScanPartRole?
    public init(sessionID: String = UUID().uuidString, packageName: String, packageType: PackageType, captureMode: CaptureModeID, notes: String = "", createdAt: Date = Date(), presetID: PackagingPresetID? = nil, preflight: ScanPreflightResult? = nil, treatmentMode: TransparentTreatmentMode? = nil, partRole: ScanPartRole? = nil) { self.sessionID = sessionID; self.packageName = packageName; self.packageType = packageType; self.captureMode = captureMode; self.notes = notes; self.createdAt = createdAt; self.presetID = presetID; self.preflight = preflight; self.treatmentMode = treatmentMode; self.partRole = partRole }
    public var role: ScanPartRole { partRole ?? .assembled }
    /// Coverage preset for this scan: the chosen preset, steep for the body interior.
    public var capturePreset: PackagingPreset { PackagingPresetCatalog.preset(for: presetID, role: role) }
}

public enum NewScanDraftError: Error, Sendable, Equatable { case emptyName, nameTooLong, notesTooLong, interiorNeedsHandheldOrbit }
public enum NewScanDraftValidator {
    public static let maximumNameLength = 120
    public static let maximumNotesLength = 500
    public static func make(name: String, type: PackageType, mode: CaptureModeID, notes: String = "", now: Date = Date(), sessionID: String = UUID().uuidString, presetID: PackagingPresetID? = nil, preflight: ScanPreflightResult? = nil, treatmentMode: TransparentTreatmentMode? = nil, partRole: ScanPartRole = .assembled) throws -> NewScanDraft {
        let normalizedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalizedNotes = notes.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedName.isEmpty else { throw NewScanDraftError.emptyName }
        guard normalizedName.count <= maximumNameLength else { throw NewScanDraftError.nameTooLong }
        guard normalizedNotes.count <= maximumNotesLength else { throw NewScanDraftError.notesTooLong }
        // The steep interior orbit is walked by hand; a fixed turntable camera cannot look in.
        guard !(partRole == .bodyInterior && presetID == .turntable) else { throw NewScanDraftError.interiorNeedsHandheldOrbit }
        return NewScanDraft(sessionID: sessionID, packageName: normalizedName, packageType: type, captureMode: mode, notes: normalizedNotes, createdAt: now, presetID: presetID, preflight: preflight, treatmentMode: treatmentMode, partRole: partRole)
    }
}

public struct NewScanWorkflowModel: Sendable, Equatable {
    public enum State: Sendable, Equatable { case editing, validationFailed(String), started(NewScanDraft), cancelled }
    public private(set) var state: State = .editing
    public init() {}
    public mutating func start(name: String, type: PackageType, mode: CaptureModeID, notes: String = "", now: Date = Date(), sessionID: String = UUID().uuidString, presetID: PackagingPresetID? = nil, preflight: ScanPreflightResult? = nil, treatmentMode: TransparentTreatmentMode? = nil, partRole: ScanPartRole = .assembled) -> NewScanDraft? {
        do { let draft = try NewScanDraftValidator.make(name: name, type: type, mode: mode, notes: notes, now: now, sessionID: sessionID, presetID: presetID, preflight: preflight, treatmentMode: treatmentMode, partRole: partRole); state = .started(draft); return draft }
        catch let error as NewScanDraftError { state = .validationFailed(String(describing: error)); return nil }
        catch { state = .validationFailed("invalid") ; return nil }
    }
    public mutating func cancel() { state = .cancelled }
}

public struct SessionStorageLayout: Sendable, Equatable {
    public let root: URL
    public let sessionID: String
    public init(root: URL, sessionID: String) { self.root = root; self.sessionID = sessionID }
    public var sessionRoot: URL { root.appendingPathComponent(sessionID, isDirectory: true) }
    public var metadata: URL { sessionRoot.appendingPathComponent("metadata.json") }
    public var state: URL { sessionRoot.appendingPathComponent("state.json") }
    public var images: URL { sessionRoot.appendingPathComponent("images", isDirectory: true) }
    public var previews: URL { sessionRoot.appendingPathComponent("previews", isDirectory: true) }
    public var photoRecords: URL { sessionRoot.appendingPathComponent("records", isDirectory: true) }
    public var photoMetadata: URL { sessionRoot.appendingPathComponent("metadata", isDirectory: true).appendingPathComponent("photos.json") }
    public var temporary: URL { sessionRoot.appendingPathComponent("tmp", isDirectory: true) }
    public var galleryAudit: URL { sessionRoot.appendingPathComponent("gallery-audit.json") }
    public var finalization: URL { sessionRoot.appendingPathComponent("finalization.json") }
    /// A session folder is recognised by its own layout (metadata, state, images or records), so
    /// sibling folders under the root such as `exports/` (finalized packages) are never listed as
    /// sessions. A session whose metadata is damaged still has state/images and stays visible.
    public func hasSessionStructure(fileManager: FileManager = .default) -> Bool {
        [metadata, state, images, photoRecords].contains { fileManager.fileExists(atPath: $0.path) }
    }
}

public enum SessionStorageError: Error, Sendable, Equatable { case invalidID, duplicateID, interruptedWrite, missingRecord }

public enum SessionTransactionStage: String, Codable, Sendable, Equatable { case prepared, sourceStaged, recordStaged, stateStaged, sourceCommitted, recordCommitted, stateCommitted, committed }
public struct SessionTransactionMarker: Codable, Sendable, Equatable {
    public let captureID: String
    public let sourceFilename: String
    public let recordFilename: String
    public let stage: SessionTransactionStage
    public init(captureID: String, sourceFilename: String, recordFilename: String, stage: SessionTransactionStage) { self.captureID = captureID; self.sourceFilename = sourceFilename; self.recordFilename = recordFilename; self.stage = stage }
}

public struct AcceptedCaptureRecord: Codable, Sendable, Equatable {
    public let captureID: String
    public let sequence: Int
    public let sourceFilename: String
    public let metadataFilename: String
    public let acceptedAt: Date
    public let poseBinding: PoseCaptureBinding?
    public let motionBinding: MotionCaptureBinding?
    public let passMetadata: CapturePassMetadata?
    public let manualAudit: ManualCaptureAudit?
    public let turntableEvidence: TurntableObservation?
    /// PL-0535: station mode and Studio's shot fields (absent in records from other modes).
    public let stationShot: StationShotRecord?
    public init(captureID: String, sequence: Int, sourceFilename: String, metadataFilename: String, acceptedAt: Date = Date(), poseBinding: PoseCaptureBinding? = nil, motionBinding: MotionCaptureBinding? = nil, passMetadata: CapturePassMetadata? = nil, manualAudit: ManualCaptureAudit? = nil, turntableEvidence: TurntableObservation? = nil, stationShot: StationShotRecord? = nil) { self.captureID = captureID; self.sequence = sequence; self.sourceFilename = sourceFilename; self.metadataFilename = metadataFilename; self.acceptedAt = acceptedAt; self.poseBinding = poseBinding; self.motionBinding = motionBinding; self.passMetadata = passMetadata; self.manualAudit = manualAudit; self.turntableEvidence = turntableEvidence; self.stationShot = stationShot }
}

public enum SessionReopenDisposition: Sendable, Equatable { case resumable(PersistedSessionState), blocked(String) }

public actor ScanSessionStore {
    private let layout: SessionStorageLayout
    private let fileManager: FileManager
    private let failureInjector: (@Sendable (String) -> Bool)?
    public init(layout: SessionStorageLayout, fileManager: FileManager = .default, failureInjector: (@Sendable (String) -> Bool)? = nil) { self.layout = layout; self.fileManager = fileManager; self.failureInjector = failureInjector }
    public func create(_ draft: NewScanDraft) throws {
        guard draft.sessionID == layout.sessionID, validID(draft.sessionID) else { throw SessionStorageError.invalidID }
        guard !fileManager.fileExists(atPath: layout.sessionRoot.path) else { throw SessionStorageError.duplicateID }
        try fileManager.createDirectory(at: layout.images, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: layout.previews, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: layout.photoRecords, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: layout.temporary, withIntermediateDirectories: true)
        try atomicWrite(JSONEncoder().encode(draft), to: layout.metadata)
        try atomicWrite(JSONEncoder().encode(PersistedSessionState(sessionID: draft.sessionID, nextSequence: 0, epoch: 0, acceptedIDs: [])), to: layout.state)
    }
    public func writeState(_ data: Data) throws { try atomicWrite(data, to: layout.state) }
    public func storeSource(_ data: Data, named name: String) throws -> URL {
        guard validID(name), !name.contains("/") else { throw SessionStorageError.invalidID }
        let destination = layout.images.appendingPathComponent(name)
        guard !fileManager.fileExists(atPath: destination.path) else { throw SessionStorageError.duplicateID }
        try data.write(to: destination, options: .atomic); return destination
    }

    public func storeAcceptedCapture(source: Data, record: AcceptedCaptureRecord, metadata: Data, state: Data) throws {
        guard validID(record.captureID), record.sequence >= 0 else { throw SessionStorageError.invalidID }
        let sourceName = record.sourceFilename
        let recordName = record.metadataFilename
        guard validID(sourceName.replacingOccurrences(of: ".", with: "_")), validID(recordName.replacingOccurrences(of: ".", with: "_")) else { throw SessionStorageError.invalidID }
        let sourceURL = layout.images.appendingPathComponent(sourceName)
        let recordURL = layout.photoRecords.appendingPathComponent(recordName)
        guard !fileManager.fileExists(atPath: sourceURL.path), !fileManager.fileExists(atPath: recordURL.path) else { throw SessionStorageError.duplicateID }
        let transaction = layout.temporary.appendingPathComponent(".txn-\(record.captureID)-\(UUID().uuidString)", isDirectory: true)
        try fileManager.createDirectory(at: transaction, withIntermediateDirectories: true)
        let sourceStage = transaction.appendingPathComponent(sourceName)
        let recordStage = transaction.appendingPathComponent(recordName)
        let stateStage = transaction.appendingPathComponent("state.json")
        let previousState = transaction.appendingPathComponent("previous-state.json")
        let markerURL = transaction.appendingPathComponent("marker.json")
        do {
            try perform("transaction.prepare", { try Data(contentsOf: layout.state).write(to: previousState, options: .atomic) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .prepared), to: markerURL)
            try perform("transaction.sourceStage", { try source.write(to: sourceStage, options: .atomic) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .sourceStaged), to: markerURL)
            let canonicalRecord = (try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: metadata)) ?? record
            try perform("transaction.recordStage", { try JSONEncoder().encode(canonicalRecord).write(to: recordStage, options: .atomic) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .recordStaged), to: markerURL)
            try perform("transaction.stateStage", { try state.write(to: stateStage, options: .atomic) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .stateStaged), to: markerURL)
            try perform("transaction.sourceCommit", { try fileManager.moveItem(at: sourceStage, to: sourceURL) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .sourceCommitted), to: markerURL)
            try perform("transaction.recordCommit", { try fileManager.moveItem(at: recordStage, to: recordURL) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .recordCommitted), to: markerURL)
            try perform("transaction.stateCommit", { try atomicWrite(state, to: layout.state) })
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .stateCommitted), to: markerURL)
            try writeMarker(SessionTransactionMarker(captureID: record.captureID, sourceFilename: sourceName, recordFilename: recordName, stage: .committed), to: markerURL)
            try fileManager.removeItem(at: transaction)
        } catch {
            // Before the first marker, no accepted file has been committed and
            // recovery has no journal to read. Remove only this unmarked txn.
            if !fileManager.fileExists(atPath: markerURL.path) {
                try? fileManager.removeItem(at: transaction)
            }
            throw error
        }
    }

    /// Accepted capture entry point used by the capture flow.  Pose and motion
    /// are bound from the shutter-aligned still timestamp before the canonical
    /// record enters the same source/record/state transaction.
    public func storeAcceptedCapture(still: AcceptedStill, record: AcceptedCaptureRecord, metadata: Data, state: Data, poses: PoseBuffer, motion: MotionBuffer, bridge: TimestampDomainBridge? = nil) throws {
        let evidence = AcceptedStillEvidenceBinder.bind(still: still, poses: poses, motion: motion, bridge: bridge)
        let enriched = AcceptedCaptureRecord(captureID: record.captureID, sequence: record.sequence, sourceFilename: record.sourceFilename, metadataFilename: record.metadataFilename, acceptedAt: record.acceptedAt, poseBinding: evidence.pose ?? record.poseBinding, motionBinding: evidence.motion ?? record.motionBinding, passMetadata: record.passMetadata, manualAudit: record.manualAudit, turntableEvidence: record.turntableEvidence, stationShot: record.stationShot)
        let enrichedMetadata = try JSONEncoder().encode(enriched)
        try storeAcceptedCapture(source: still.sourceBytes, record: enriched, metadata: enrichedMetadata, state: state)
    }

    public func reopen(requiredSourceIDs: Set<String>, supportedVersion: String = "1.0.0") throws -> SessionReopenDisposition {
        try recoverStaleTemps()
        guard let stateData = try? Data(contentsOf: layout.state), let state = try? JSONDecoder().decode(PersistedSessionState.self, from: stateData) else { return .blocked("missing_state") }
        guard state.sessionID == layout.sessionID else { return .blocked("session_id_mismatch") }
        let sourceIDs = Set((try? fileManager.contentsOfDirectory(at: layout.images, includingPropertiesForKeys: nil).map { $0.deletingPathExtension().lastPathComponent }) ?? [])
        let records = (try? fileManager.contentsOfDirectory(at: layout.photoRecords, includingPropertiesForKeys: nil).compactMap { url -> AcceptedCaptureRecord? in guard let data = try? Data(contentsOf: url) else { return nil }; return try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: data) }) ?? []
        let recordIDs = Set(records.map(\.captureID))
        let recordsValid = records.allSatisfy { record in
            !record.sourceFilename.isEmpty && !record.sourceFilename.contains("/") && !record.sourceFilename.contains("\\") && fileManager.fileExists(atPath: layout.images.appendingPathComponent(record.sourceFilename).path)
        }
        guard recordsValid, Set(state.acceptedIDs).isSubset(of: sourceIDs), Set(state.acceptedIDs).isSubset(of: recordIDs) else { return .blocked("missing_or_corrupt_record") }
        let disposition = SessionResumeValidator.disposition(state: state, requiredSourceIDs: sourceIDs.union(requiredSourceIDs), supportedVersion: supportedVersion)
        switch disposition { case .resumable: return .resumable(state); case .blocked(let reason): return .blocked(reason); case .discardRequired: return .blocked("discard_required") }
    }

    private func recoverStaleTemps() throws {
        guard let files = try? fileManager.contentsOfDirectory(at: layout.temporary, includingPropertiesForKeys: nil) else { return }
        for file in files {
            if file.lastPathComponent.hasPrefix(".txn-") { try recoverTransaction(at: file) }
            else if file.lastPathComponent.contains(".tmp-") || file.pathExtension == "tmp" { try? fileManager.removeItem(at: file) }
        }
    }

    private func writeMarker(_ marker: SessionTransactionMarker, to url: URL) throws { try JSONEncoder().encode(marker).write(to: url, options: .atomic) }
    private func recoverTransaction(at transaction: URL) throws {
        guard let markerData = try? Data(contentsOf: transaction.appendingPathComponent("marker.json")), let marker = try? JSONDecoder().decode(SessionTransactionMarker.self, from: markerData) else { throw SessionStorageError.interruptedWrite }
        let sourceURL = layout.images.appendingPathComponent(marker.sourceFilename)
        let recordURL = layout.photoRecords.appendingPathComponent(marker.recordFilename)
        let stagedSource = transaction.appendingPathComponent(marker.sourceFilename)
        let stagedRecord = transaction.appendingPathComponent(marker.recordFilename)
        let stagedState = transaction.appendingPathComponent("state.json")
        let previousState = transaction.appendingPathComponent("previous-state.json")
        let hasFinals = fileManager.fileExists(atPath: sourceURL.path) && fileManager.fileExists(atPath: recordURL.path)
        let stateMatches = (try? Data(contentsOf: layout.state)) == (try? Data(contentsOf: stagedState))
        if marker.stage == .committed || marker.stage == .stateCommitted || (hasFinals && stateMatches) {
            try? fileManager.removeItem(at: transaction)
            return
        }
        // Any incomplete publication is rolled back to the exact pre-capture
        // state.  This handles a crash after either final move as well as a
        // crash before state replacement, without trusting the marker alone.
        if let oldState = try? Data(contentsOf: previousState) { try atomicWrite(oldState, to: layout.state) }
        for url in [sourceURL, recordURL, stagedSource, stagedRecord, stagedState] where fileManager.fileExists(atPath: url.path) { try? fileManager.removeItem(at: url) }
        try? fileManager.removeItem(at: transaction)
    }
    private func perform(_ label: String, _ operation: () throws -> Void) throws {
        if failureInjector?(label) == true { throw SessionStorageError.interruptedWrite }
        try operation()
    }
    private func atomicWrite(_ data: Data, to destination: URL) throws {
        let temporary = layout.temporary.appendingPathComponent(".\(destination.lastPathComponent).tmp-\(UUID().uuidString)")
        do {
            try data.write(to: temporary, options: .atomic)
            if fileManager.fileExists(atPath: destination.path) { _ = try fileManager.replaceItemAt(destination, withItemAt: temporary, backupItemName: nil, options: .usingNewMetadataOnly) }
            else { try fileManager.moveItem(at: temporary, to: destination) }
        }
        catch { try? fileManager.removeItem(at: temporary); if errorIsInterruption(error) { throw SessionStorageError.interruptedWrite }; throw error }
    }
    private func validID(_ value: String) -> Bool { !value.isEmpty && value.count <= 128 && value.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }
    }
    private func errorIsInterruption(_ error: Error) -> Bool { (error as NSError).code == NSUserCancelledError }
}

public struct GalleryEntry: Sendable, Equatable, Identifiable {
    public let id: String
    public let previewPath: String?
    public let sourcePath: String
    public let sequence: Int
    public let status: String
    public init(id: String, previewPath: String?, sourcePath: String, sequence: Int, status: String = "accepted") { self.id = id; self.previewPath = previewPath; self.sourcePath = sourcePath; self.sequence = sequence; self.status = status }
}
public enum GalleryMutationError: Error, Sendable, Equatable { case notFound, confirmationRequired, invalidReplacement }
public struct GalleryModel: Sendable, Equatable {
    public private(set) var entries: [GalleryEntry]
    public private(set) var replacementTrace: [String: String] = [:]
    public init(entries: [GalleryEntry]) { self.entries = entries.sorted { $0.sequence < $1.sequence } }
    public mutating func delete(id: String, confirmed: Bool) throws { guard confirmed else { throw GalleryMutationError.confirmationRequired }; guard entries.contains(where: { $0.id == id }) else { throw GalleryMutationError.notFound }; entries.removeAll { $0.id == id } }
    public mutating func retake(replacing id: String, with replacement: GalleryEntry) throws { guard entries.contains(where: { $0.id == id }), replacement.id != id else { throw GalleryMutationError.invalidReplacement }; replacementTrace[id] = replacement.id; entries.append(replacement); entries.sort { $0.sequence < $1.sequence } }
}

public enum GalleryLoadError: Error, Sendable, Equatable { case corruptRecord(String) }
public struct GalleryAuditEvent: Codable, Sendable, Equatable {
    public let action: String
    public let captureID: String
    public let replacementID: String?
    public let timestamp: Date
    public init(action: String, captureID: String, replacementID: String? = nil, timestamp: Date = Date()) { self.action = action; self.captureID = captureID; self.replacementID = replacementID; self.timestamp = timestamp }
}

public actor SessionGalleryStore {
    private let layout: SessionStorageLayout
    private let fileManager: FileManager
    private let failureInjector: (@Sendable (String) -> Bool)?
    public init(layout: SessionStorageLayout, fileManager: FileManager = .default, failureInjector: (@Sendable (String) -> Bool)? = nil) { self.layout = layout; self.fileManager = fileManager; self.failureInjector = failureInjector }

    public func load() throws -> [GalleryEntry] {
        guard let files = try? fileManager.contentsOfDirectory(at: layout.photoRecords, includingPropertiesForKeys: nil) else { return [] }
        return try files.filter { $0.pathExtension == "json" }.compactMap { file in
            guard let data = try? Data(contentsOf: file), let record = try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: data) else { throw GalleryLoadError.corruptRecord(file.lastPathComponent) }
            let source = layout.images.appendingPathComponent(record.sourceFilename)
            let preview = layout.previews.appendingPathComponent("\(record.captureID)-thumbnail.jpg")
            let status = fileManager.fileExists(atPath: source.path) && fileManager.fileExists(atPath: preview.path) ? "accepted" : "degraded"
            return GalleryEntry(id: record.captureID, previewPath: preview.path, sourcePath: source.path, sequence: record.sequence, status: status)
        }.sorted { $0.sequence < $1.sequence }
    }

    /// Production export seam: resolve accepted records and immutable source
    /// bytes from the canonical session before invoking the finalizer.
    public func finalizeAcceptedSession(manifest: Data, payloads: [String: Data], destination: URL, finalizer: SessionFinalizer = SessionFinalizer()) throws {
        let records = try load().map { entry -> AcceptedCaptureRecord in
            let url = layout.photoRecords.appendingPathComponent("\(entry.id).json")
            guard let data = try? Data(contentsOf: url), let record = try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: data) else { throw SessionStorageError.missingRecord }
            return record
        }
        let immutable = try records.reduce(into: [String: Data]()) { result, record in
            let source = layout.images.appendingPathComponent(record.sourceFilename)
            let metadata = layout.photoRecords.appendingPathComponent(record.metadataFilename)
            guard let sourceBytes = try? Data(contentsOf: source), let metadataBytes = try? Data(contentsOf: metadata) else { throw FinalizationError.invalidMetadataBinding }
            result[record.sourceFilename] = sourceBytes
            result[record.metadataFilename] = metadataBytes
        }
        let source = try CanonicalFinalizationSource(layout: layout, records: records, immutableSourceBytes: immutable)
        try finalizer.finalize(source: source, manifest: manifest, payloads: payloads, destination: destination)
    }

    /// Builds the package contract only from accepted gallery records, their
    /// immutable source bytes, and the persisted photo metadata contract.
    @discardableResult
    public func finalizeCanonicalAcceptedSession(destination: URL, finalizer: SessionFinalizer = SessionFinalizer()) throws -> FinalizationOutcome {
        let records = try canonicalRecords()
        guard let metadata = try? Data(contentsOf: layout.photoMetadata),
              let document = try? JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: metadata),
              !document.photos.isEmpty else { throw FinalizationError.invalidMetadataBinding }
        var payloads: [String: Data] = ["metadata/photos.json": metadata]
        var immutable: [String: Data] = [:]
        for record in records {
            let sourceURL = layout.images.appendingPathComponent(record.sourceFilename)
            let recordURL = layout.photoRecords.appendingPathComponent(record.metadataFilename)
            guard let source = try? Data(contentsOf: sourceURL),
                  let recordMetadata = try? Data(contentsOf: recordURL),
                  !source.isEmpty else { throw FinalizationError.invalidMetadataBinding }
            immutable[record.sourceFilename] = source
            immutable[record.metadataFilename] = recordMetadata
            payloads["images/\(record.sourceFilename)"] = source
            payloads["metadata/accepted-records/\(record.metadataFilename)"] = recordMetadata
        }
        let expectedImages = Set(records.map { "images/\($0.sourceFilename)" })
        guard Set(document.photos.map(\.imagePath)) == expectedImages else { throw FinalizationError.invalidMetadataBinding }
        guard let draftData = try? Data(contentsOf: layout.metadata),
              let draft = try? JSONDecoder().decode(NewScanDraft.self, from: draftData),
              draft.sessionID == layout.sessionID else { throw FinalizationError.invalidManifest }
        let manifest = try Self.packScanManifest(draft: draft, payloads: payloads)
        return try CanonicalSessionFinalizationWorkflow(finalizer: finalizer).finalize(layout: layout, records: records, immutableSourceBytes: immutable, manifest: manifest, payloads: payloads, destination: destination)
    }

    /// Manifest conforming to schemas/packscan/manifest.schema.json, the contract
    /// packlab_core.packscan.validate_packscan enforces on the Windows side.
    static func packScanManifest(draft: NewScanDraft, payloads: [String: Data], device: [String: String] = PackScanDeviceInfo.current) throws -> Data {
        let declarations: [[String: Any]] = payloads.keys.sorted().map { path in
            let bytes = payloads[path] ?? Data()
            // Accepted capture records have no dedicated schema kind; "other" is the canonical bucket.
            let kind = path == "metadata/photos.json" ? "photo_metadata" : (path.hasPrefix("images/") ? "image" : "other")
            return ["path": path, "kind": kind, "required": true, "authority": "source", "size_bytes": bytes.count, "sha256": SourceIntegrity.digest(bytes)]
        }
        var provenance = "packlab_ios_capture"
        let captureMode: [String: Any]
        switch draft.captureMode {
        case .freehand:
            captureMode = ["mode": "freehand", "version": 1]
        case .guidedOrbit:
            let bins = draft.capturePreset.coverage.orbit.azimuthBinCount
            captureMode = ["mode": "guided_orbit", "version": 1, "parameters": ["orbit_axis": "subject_vertical", "coverage": ["target_sector_deg": 360.0 / Double(max(2, bins)), "minimum_view_count": bins]]]
        case .turntable:
            // ponytail: the schema's turntable mode describes ONE frame per manifest; a multi-photo
            // session keeps per-photo angles in its accepted records and declares freehand, flagged
            // in provenance, until the schema gains a session-level turntable mode.
            captureMode = ["mode": "freehand", "version": 1]
            provenance = "packlab_ios_capture_turntable_session"
        }
        var manifest: [String: Any] = [
            "schema_version": PackScanWriter.schemaVersion,
            "capture_id": draft.sessionID,
            "created_at": ISO8601DateFormatter().string(from: draft.createdAt),
            "device": device,
            "capture_mode": captureMode,
            "payloads": declarations,
            "source_evidence": ["immutable": true, "authority": "original_capture", "provenance": provenance],
            "checksums": ["algorithm": "sha256", "canonicalization": PackScanWriter.checksumCanonicalization],
        ]
        if draft.role != .assembled { manifest["part_role"] = draft.role.rawValue }
        return try JSONSerialization.data(withJSONObject: manifest)
    }

    private func canonicalRecords() throws -> [AcceptedCaptureRecord] {
        guard let files = try? fileManager.contentsOfDirectory(at: layout.photoRecords, includingPropertiesForKeys: nil) else { throw SessionStorageError.missingRecord }
        let records = try files.filter { $0.pathExtension == "json" }.map { file -> AcceptedCaptureRecord in
            guard let data = try? Data(contentsOf: file), let record = try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: data) else { throw GalleryLoadError.corruptRecord(file.lastPathComponent) }
            return record
        }.sorted { $0.sequence < $1.sequence }
        guard !records.isEmpty else { throw FinalizationError.invalidManifest }
        return records
    }

    public func delete(id: String, confirmed: Bool) throws {
        guard confirmed else { throw GalleryMutationError.confirmationRequired }
        let entries = try load()
        guard let entry = entries.first(where: { $0.id == id }) else { throw GalleryMutationError.notFound }
        let recordURL = layout.photoRecords.appendingPathComponent("\(id).json")
        let audit = GalleryAuditEvent(action: "delete", captureID: id)
        var state = try loadState()
        state = PersistedSessionState(sessionID: state.sessionID, schemaVersion: state.schemaVersion, nextSequence: state.nextSequence, epoch: state.epoch, acceptedIDs: state.acceptedIDs.filter { $0 != id }, rejectedIDs: state.rejectedIDs, replacementTrace: state.replacementTrace.filter { $0.key != id && $0.value != id })
        let files = [recordURL, URL(fileURLWithPath: entry.sourcePath), entry.previewPath.map(URL.init(fileURLWithPath:))].compactMap { $0 }
        try mutate(files: files + [layout.photoMetadata]) {
            for url in files where fileManager.fileExists(atPath: url.path) { try perform("delete.\(url.lastPathComponent)") { try fileManager.removeItem(at: url) } }
            try rewritePhotoMetadata { $0.filter { $0.photoID != id } }
            try persist(state: state, audit: audit)
        }
    }

    public func retake(replacing id: String, source: Data, record: AcceptedCaptureRecord, metadata: Data) throws {
        guard record.captureID != id else { throw GalleryMutationError.invalidReplacement }
        guard try load().contains(where: { $0.id == id }) else { throw GalleryMutationError.notFound }
        let sourceURL = layout.images.appendingPathComponent(record.sourceFilename)
        let recordURL = layout.photoRecords.appendingPathComponent(record.metadataFilename)
        guard !fileManager.fileExists(atPath: sourceURL.path), !fileManager.fileExists(atPath: recordURL.path) else { throw SessionStorageError.duplicateID }
        let canonicalRecord = (try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: metadata)) ?? record
        let oldEntry = try load().first { $0.id == id }
        let oldFiles = [layout.photoRecords.appendingPathComponent("\(id).json"), layout.images.appendingPathComponent(oldEntry?.sourcePath.split(separator: "/").last.map(String.init) ?? "\(id).heic"), oldEntry?.previewPath.map(URL.init(fileURLWithPath:))].compactMap { $0 }
        let state = try loadState()
        let accepted = state.acceptedIDs.map { $0 == id ? record.captureID : $0 }
        let trace = state.replacementTrace.merging([id: record.captureID]) { _, replacement in replacement }
        let next = max(state.nextSequence, record.sequence + 1)
        let updated = PersistedSessionState(sessionID: state.sessionID, schemaVersion: state.schemaVersion, nextSequence: next, epoch: state.epoch, acceptedIDs: accepted, rejectedIDs: state.rejectedIDs, replacementTrace: trace)
        let files = oldFiles + [sourceURL, recordURL, layout.photoMetadata]
        try mutate(files: files) {
            try perform("retake.source") { try source.write(to: sourceURL, options: .atomic) }
            try perform("retake.record") { try JSONEncoder().encode(canonicalRecord).write(to: recordURL, options: .atomic) }
            try rewritePhotoMetadata { photos in
                guard photos.contains(where: { $0.photoID == id }) else { return photos }
                // The replacement's dimensions come from its own bytes; orientation is derived
                // from them and no camera measurement is claimed.
                guard let dimensions = SourceMetadataExtractor.decodedDimensions(from: source) else { throw GalleryMutationError.invalidReplacement }
                let orientation: PackScanOrientationValue = dimensions.width > dimensions.height ? .landscape : (dimensions.width < dimensions.height ? .portrait : .square)
                let replacement = PackScanPhotoMetadataWire(photoID: record.captureID, imagePath: "images/\(record.sourceFilename)", sequence: record.sequence, originalFilename: record.sourceFilename, pixelDimensions: dimensions, orientation: PackScanOrientation(value: orientation, source: .derived), focalLengthMM: PackScanNumericMeasurement(status: .unavailable), exposure: PackScanNumericMeasurement(status: .unavailable), iso: PackScanISOMeasurement(status: .unavailable), whiteBalanceKelvin: PackScanNumericMeasurement(status: .unavailable))
                return photos.filter { $0.photoID != id } + [replacement]
            }
            try persist(state: updated, audit: GalleryAuditEvent(action: "retake", captureID: id, replacementID: record.captureID))
            for url in oldFiles where url != sourceURL && url != recordURL && fileManager.fileExists(atPath: url.path) { try perform("retake.remove.\(url.lastPathComponent)") { try fileManager.removeItem(at: url) } }
        }
    }

    /// Keeps `metadata/photos.json` (when the session has one) in step with the accepted
    /// records, so finalization still binds after a gallery delete or retake.
    private func rewritePhotoMetadata(_ update: ([PackScanPhotoMetadataWire]) throws -> [PackScanPhotoMetadataWire]) throws {
        guard fileManager.fileExists(atPath: layout.photoMetadata.path) else { return }
        guard let data = try? Data(contentsOf: layout.photoMetadata), let document = try? JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: data) else { throw GalleryLoadError.corruptRecord("photos.json") }
        let photos = try update(document.photos)
        let updated = PackScanPhotoMetadataDocument(photos: photos)
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let bytes = try encoder.encode(updated)
        try perform("mutation.photoMetadata") { try bytes.write(to: layout.photoMetadata, options: .atomic) }
    }

    private func loadState() throws -> PersistedSessionState {
        guard let data = try? Data(contentsOf: layout.state), let state = try? JSONDecoder().decode(PersistedSessionState.self, from: data) else { throw SessionStorageError.missingRecord }
        return state
    }

    private func persist(state: PersistedSessionState, audit event: GalleryAuditEvent) throws {
        let url = layout.galleryAudit
        var events = (try? JSONDecoder().decode([GalleryAuditEvent].self, from: Data(contentsOf: url))) ?? []
        events.append(event)
        let encoder = JSONEncoder(); encoder.outputFormatting = [.sortedKeys]
        let stateData = try encoder.encode(state)
        let auditData = try encoder.encode(events)
        let stateTemp = layout.temporary.appendingPathComponent(".gallery-state-\(UUID().uuidString).tmp")
        let auditTemp = layout.temporary.appendingPathComponent(".gallery-audit-\(UUID().uuidString).tmp")
        try perform("mutation.stateStage") { try stateData.write(to: stateTemp, options: .atomic) }
        try perform("mutation.auditStage") { try auditData.write(to: auditTemp, options: .atomic) }
        if fileManager.fileExists(atPath: layout.state.path) { try perform("mutation.stateCommit") { _ = try fileManager.replaceItemAt(layout.state, withItemAt: stateTemp, backupItemName: nil, options: .usingNewMetadataOnly) } } else { try perform("mutation.stateCommit") { try fileManager.moveItem(at: stateTemp, to: layout.state) } }
        if fileManager.fileExists(atPath: url.path) { try perform("mutation.auditCommit") { _ = try fileManager.replaceItemAt(url, withItemAt: auditTemp, backupItemName: nil, options: .usingNewMetadataOnly) } } else { try perform("mutation.auditCommit") { try fileManager.moveItem(at: auditTemp, to: url) } }
    }

    private func mutate(files: [URL], operation: () throws -> Void) throws {
        let stateURL = layout.state
        let auditURL = layout.galleryAudit
        let affectedPaths = Set((files + [stateURL, auditURL]).map(\.path))
        var backup: [String: Data] = [:]
        for url in files + [stateURL, auditURL] {
            if let data = try? Data(contentsOf: url) { backup[url.path] = data }
        }
        do { try operation() }
        catch {
            for path in affectedPaths {
                let url = URL(fileURLWithPath: path)
                if let data = backup[path] { try? data.write(to: url, options: .atomic) }
                else { try? fileManager.removeItem(at: url) }
            }
            throw error
        }
    }

    private func perform(_ label: String, _ operation: () throws -> Void) throws {
        if failureInjector?(label) == true { throw SessionStorageError.interruptedWrite }
        try operation()
    }
}

public enum ResumeDisposition: Sendable, Equatable { case resumable, discardRequired, blocked(String) }
public struct PersistedSessionState: Codable, Sendable, Equatable {
    public let sessionID: String
    public let schemaVersion: String
    public let nextSequence: Int
    public let epoch: Int
    public let acceptedIDs: [String]
    public let rejectedIDs: [String]
    public let replacementTrace: [String: String]
    public init(sessionID: String, schemaVersion: String = "1.0.0", nextSequence: Int, epoch: Int, acceptedIDs: [String], rejectedIDs: [String] = [], replacementTrace: [String: String] = [:]) { self.sessionID = sessionID; self.schemaVersion = schemaVersion; self.nextSequence = nextSequence; self.epoch = epoch; self.acceptedIDs = acceptedIDs; self.rejectedIDs = rejectedIDs; self.replacementTrace = replacementTrace }
    enum CodingKeys: String, CodingKey { case sessionID, schemaVersion, nextSequence, epoch, acceptedIDs, rejectedIDs, replacementTrace }
    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = try values.decode(String.self, forKey: .sessionID); schemaVersion = try values.decode(String.self, forKey: .schemaVersion); nextSequence = try values.decode(Int.self, forKey: .nextSequence); epoch = try values.decode(Int.self, forKey: .epoch); acceptedIDs = try values.decode([String].self, forKey: .acceptedIDs); rejectedIDs = try values.decodeIfPresent([String].self, forKey: .rejectedIDs) ?? []; replacementTrace = try values.decodeIfPresent([String: String].self, forKey: .replacementTrace) ?? [:]
    }
}
public enum SessionResumeValidator {
    public static func disposition(state: PersistedSessionState?, requiredSourceIDs: Set<String>, supportedVersion: String = "1.0.0") -> ResumeDisposition {
        guard let state else { return .blocked("missing_state") }
        guard state.schemaVersion == supportedVersion else { return .blocked("version_mismatch") }
        guard state.nextSequence >= state.acceptedIDs.count else { return .blocked("invalid_sequence") }
        guard Set(state.acceptedIDs).isSubset(of: requiredSourceIDs) else { return .blocked("missing_source") }
        return .resumable
    }
}

public struct SessionResumeCandidate: Sendable, Equatable, Identifiable {
    public let id: String
    public let draft: NewScanDraft?
    public let disposition: ResumeDisposition
    public let state: PersistedSessionState?
    public init(id: String, draft: NewScanDraft?, disposition: ResumeDisposition, state: PersistedSessionState?) { self.id = id; self.draft = draft; self.disposition = disposition; self.state = state }
}

public actor SessionDiscoveryService {
    private let root: URL
    private let fileManager: FileManager
    public init(root: URL, fileManager: FileManager = .default) { self.root = root; self.fileManager = fileManager }
    public func discover() async -> [SessionResumeCandidate] {
        guard let directories = try? fileManager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey]) else { return [] }
        var candidates: [SessionResumeCandidate] = []
        for directory in directories where directory.hasDirectoryPath {
            let id = directory.lastPathComponent
            let layout = SessionStorageLayout(root: root, sessionID: id)
            guard layout.hasSessionStructure(fileManager: fileManager) else { continue }
            let draft = (try? Data(contentsOf: layout.metadata)).flatMap { try? JSONDecoder().decode(NewScanDraft.self, from: $0) }
            let decodedState = (try? Data(contentsOf: layout.state)).flatMap { try? JSONDecoder().decode(PersistedSessionState.self, from: $0) }
            var state = decodedState
            let disposition: ResumeDisposition
            if state != nil {
                do {
                    let reopened = try await ScanSessionStore(layout: layout).reopen(requiredSourceIDs: [])
                    switch reopened { case .resumable(let authoritative): state = authoritative; disposition = .resumable; case .blocked(let reason): disposition = .blocked(reason) }
                } catch { disposition = .blocked("corrupt_transaction") }
            } else { disposition = .blocked("missing_state") }
            candidates.append(SessionResumeCandidate(id: id, draft: draft, disposition: disposition, state: state))
        }
        return candidates.sorted { $0.id < $1.id }
    }
}

public struct ActiveScanSession: Sendable, Equatable {
    public let draft: NewScanDraft
    public let state: PersistedSessionState
    public init(draft: NewScanDraft, state: PersistedSessionState) { self.draft = draft; self.state = state }
}

public actor ActiveScanSessionRegistry {
    private var active: ActiveScanSession?
    public init() {}
    public func install(_ session: ActiveScanSession) { active = session }
    public func current() -> ActiveScanSession? { active }
    public func clear() { active = nil }
}

public enum FinalizationError: Error, Sendable, Equatable, LocalizedError {
    /// `detail` is the plain-words cause (e.g. not enough free space), shown to the operator.
    case missingPhoto, invalidMetadataBinding, checksumFailure, invalidManifest, packagingFailed(detail: String)
    public var errorDescription: String? {
        switch self {
        case .missingPhoto: return "the scan has no accepted photos"
        case .invalidMetadataBinding: return "the photo records do not match the saved photos"
        case .checksumFailure: return "a photo changed after it was accepted (checksum mismatch)"
        case .invalidManifest: return "the scan description is invalid or has no accepted photos"
        case .packagingFailed(let detail): return "the scan package could not be written: \(detail)"
        }
    }
}
/// `alreadyFinalized`: the committed package still matches its record, so nothing was rewritten.
public enum FinalizationOutcome: Sendable, Equatable { case committed, alreadyFinalized }
public struct FinalizationInput: Sendable { public let manifest: Data; public let payloads: [String: Data]; public let destination: URL; public let sessionRoot: URL?; public init(manifest: Data, payloads: [String: Data], destination: URL, sessionRoot: URL? = nil) { self.manifest = manifest; self.payloads = payloads; self.destination = destination; self.sessionRoot = sessionRoot } }

/// Production finalization source: accepted records and immutable bytes are
/// resolved from the canonical session layout before the package is built.
public struct CanonicalFinalizationSource: Sendable {
    public let sessionRoot: URL
    public let records: [AcceptedCaptureRecord]
    public let immutableSourceBytes: [String: Data]
    public init(layout: SessionStorageLayout, records: [AcceptedCaptureRecord], immutableSourceBytes: [String: Data]) throws {
        guard !records.isEmpty else { throw FinalizationError.invalidManifest }
        guard records.allSatisfy({ immutableSourceBytes[$0.sourceFilename] != nil && immutableSourceBytes[$0.metadataFilename] != nil }) else { throw FinalizationError.invalidMetadataBinding }
        self.sessionRoot = layout.sessionRoot; self.records = records.sorted { $0.sequence < $1.sequence }; self.immutableSourceBytes = immutableSourceBytes
    }
    public func input(manifest: Data, payloads: [String: Data], destination: URL) throws -> FinalizationInput {
        guard !records.isEmpty else { throw FinalizationError.invalidManifest }
        guard records.allSatisfy({ record in
            guard let source = immutableSourceBytes[record.sourceFilename], let metadata = immutableSourceBytes[record.metadataFilename] else { return false }
            return payloads.values.contains(source) && payloads.values.contains(metadata)
        }) else { throw FinalizationError.invalidMetadataBinding }
        return FinalizationInput(manifest: manifest, payloads: payloads, destination: destination, sessionRoot: sessionRoot)
    }
}
public struct SessionFinalizer: Sendable {
    private let failureInjector: (@Sendable (String) -> Bool)?
    private let availableBytes: @Sendable (URL) -> Int64?
    /// `availableBytes` reports free space on the session volume (nil = unknown, check skipped).
    public init(failureInjector: (@Sendable (String) -> Bool)? = nil, availableBytes: (@Sendable (URL) -> Int64?)? = nil) {
        self.failureInjector = failureInjector
        if let availableBytes { self.availableBytes = availableBytes } else {
            self.availableBytes = { url in (try? url.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?.volumeAvailableCapacityForImportantUsage }
        }
    }
    @discardableResult
    public func finalize(source: CanonicalFinalizationSource, manifest: Data, payloads: [String: Data], destination: URL) throws -> FinalizationOutcome {
        try finalize(source.input(manifest: manifest, payloads: payloads, destination: destination))
    }
    /// The committed record when `destination` is this session's exported package and its
    /// bytes still match the recorded size and SHA-256; nil when missing, stale or corrupt.
    public static func intactExport(sessionRoot: URL, destination: URL) -> SessionFinalizationRecord? {
        guard let data = try? Data(contentsOf: sessionRoot.appendingPathComponent("finalization.json")),
              let record = try? JSONDecoder().decode(SessionFinalizationRecord.self, from: data),
              record.state == .exported, record.sessionID == sessionRoot.lastPathComponent, record.packagePath == destination.path,
              let sha = record.packageSHA256, let package = try? Data(contentsOf: destination),
              package.count == record.packageBytes, SourceIntegrity.digest(package) == sha else { return nil }
        return record
    }
    static func outOfSpaceDetail(neededBytes: Int64, availableBytes: Int64?) -> String {
        let mb: (Int64) -> Int64 = { ($0 + 1_048_575) / 1_048_576 }
        let free = availableBytes.map { ", \(mb($0)) MB free" } ?? ""
        return "Not enough free space on the iPhone (needs about \(mb(neededBytes)) MB\(free)). Free up space and finalize again."
    }
    /// Plain-words cause of an unexpected (non-FinalizationError) failure.
    static func plainDetail(_ error: Error, neededBytes: Int64) -> String {
        let ns = error as NSError
        let posix = (ns.userInfo[NSUnderlyingErrorKey] as? NSError).flatMap { $0.domain == NSPOSIXErrorDomain ? $0 : nil } ?? ns
        if (ns.domain == NSCocoaErrorDomain && ns.code == CocoaError.fileWriteOutOfSpace.rawValue) || (posix.domain == NSPOSIXErrorDomain && posix.code == Int(ENOSPC)) {
            return outOfSpaceDetail(neededBytes: neededBytes, availableBytes: nil)
        }
        if let writer = error as? PackScanWriterError { return "package writer error \(writer)" }
        return "\(ns.localizedDescription) (\(ns.domain) \(ns.code))"
    }
    public func validate(_ input: FinalizationInput) throws {
        guard let object = try? JSONSerialization.jsonObject(with: input.manifest) as? [String: Any], object["schema_version"] as? String == PackScanWriter.schemaVersion, let captureID = object["capture_id"] as? String, !captureID.isEmpty, let declared = object["payloads"] as? [[String: Any]], declared.count >= 2, let checksums = object["checksums"] as? [String: Any], checksums["algorithm"] as? String == "sha256", checksums["canonicalization"] as? String == PackScanWriter.checksumCanonicalization else { throw FinalizationError.invalidManifest }
        let paths = declared.compactMap { $0["path"] as? String }
        guard paths.count == declared.count, Set(paths).count == paths.count, Set(input.payloads.keys) == Set(paths), paths.allSatisfy(safePayloadPath) else { throw FinalizationError.invalidManifest }
        guard input.payloads.keys.contains("metadata/photos.json"), declared.contains(where: { ($0["path"] as? String)?.hasPrefix("images/") == true }) else { throw FinalizationError.missingPhoto }
        guard let metadataBytes = input.payloads["metadata/photos.json"], let document = try? JSONDecoder().decode(PackScanPhotoMetadataDocument.self, from: metadataBytes), !document.photos.isEmpty else { throw FinalizationError.invalidMetadataBinding }
        for photo in document.photos {
            guard let bytes = input.payloads[photo.imagePath], !bytes.isEmpty else { throw FinalizationError.invalidMetadataBinding }
            guard photo.imagePath == "images/\(photo.originalFilename)", photo.sequence >= 0, photo.pixelDimensions.width > 0, photo.pixelDimensions.height > 0 else { throw FinalizationError.invalidMetadataBinding }
        }
        for item in declared {
            guard let path = item["path"] as? String, item["kind"] is String, item["required"] is Bool, item["authority"] is String, let bytes = input.payloads[path], let size = item["size_bytes"] as? Int, bytes.count == size else { throw FinalizationError.checksumFailure }
            guard let digest = item["sha256"] as? String, digest.count == 64, digest == digest.lowercased(), digest == SourceIntegrity.digest(bytes) else { throw FinalizationError.checksumFailure }
        }
    }
    @discardableResult
    public func finalize(_ input: FinalizationInput) throws -> FinalizationOutcome {
        // ponytail: ~3x payload covers the in-memory archive, the .partial file and the record; tune if real devices disagree.
        let neededBytes = Int64(input.payloads.values.reduce(0) { $0 + $1.count }) * 3
        do {
            try validate(input)
            let fileManager = FileManager.default
            guard let sessionRoot = input.sessionRoot else {
                try PackScanWriter().write(manifestJSON: input.manifest, payloads: input.payloads, to: input.destination)
                return .committed
            }
            // Finalizing an already exported session again is a no-op while its package is intact.
            if Self.intactExport(sessionRoot: sessionRoot, destination: input.destination) != nil { return .alreadyFinalized }
            if let available = availableBytes(sessionRoot), available < neededBytes {
                throw FinalizationError.packagingFailed(detail: Self.outOfSpaceDetail(neededBytes: neededBytes, availableBytes: available))
            }
            let finalizationURL = sessionRoot.appendingPathComponent("finalization.json")
            let packageTemp = input.destination.deletingLastPathComponent().appendingPathComponent(".packscan-\(UUID().uuidString).partial")
            let recordTemp = sessionRoot.appendingPathComponent(".finalization-\(UUID().uuidString).tmp")
            let oldRecord = try? Data(contentsOf: finalizationURL)
            var packageCommitted = false
            do {
                if failureInjector?("finalization.packageWrite") == true { throw FinalizationError.packagingFailed(detail: "injected failure") }
                try PackScanWriter().write(manifestJSON: input.manifest, payloads: input.payloads, to: packageTemp)
                let record = SessionFinalizationRecord(sessionID: sessionRoot.lastPathComponent, state: .exported, packagePath: input.destination.path, packageBytes: nil, packageSHA256: nil)
                if failureInjector?("finalization.record") == true { throw FinalizationError.packagingFailed(detail: "injected failure") }
                try JSONEncoder().encode(record).write(to: recordTemp, options: .atomic)
                if failureInjector?("finalization.packageMove") == true { throw FinalizationError.packagingFailed(detail: "injected failure") }
                if failureInjector?("finalization.packageCommit") == true { throw FinalizationError.packagingFailed(detail: "injected failure") }
                // A package already at the destination is missing from, or no longer matches, the
                // record (intact ones returned above): replace it atomically instead of failing.
                if fileManager.fileExists(atPath: input.destination.path) { _ = try fileManager.replaceItemAt(input.destination, withItemAt: packageTemp, backupItemName: nil, options: []) } else { try fileManager.moveItem(at: packageTemp, to: input.destination) }
                packageCommitted = true
                let packageData = try Data(contentsOf: input.destination)
                if failureInjector?("finalization.checksum") == true { throw FinalizationError.checksumFailure }
                let committedRecord = SessionFinalizationRecord(sessionID: sessionRoot.lastPathComponent, state: .exported, packagePath: input.destination.path, packageBytes: packageData.count, packageSHA256: SourceIntegrity.digest(packageData))
                if failureInjector?("finalization.recordCommit") == true { throw FinalizationError.packagingFailed(detail: "injected failure") }
                try JSONEncoder().encode(committedRecord).write(to: recordTemp, options: .atomic)
                if fileManager.fileExists(atPath: finalizationURL.path) { _ = try fileManager.replaceItemAt(finalizationURL, withItemAt: recordTemp, backupItemName: nil, options: .usingNewMetadataOnly) } else { try fileManager.moveItem(at: recordTemp, to: finalizationURL) }
            } catch {
                try? fileManager.removeItem(at: packageTemp)
                if packageCommitted { try? fileManager.removeItem(at: input.destination) }
                try? fileManager.removeItem(at: recordTemp)
                if let oldRecord { try? oldRecord.write(to: finalizationURL, options: .atomic) }
                else { try? fileManager.removeItem(at: finalizationURL) }
                throw error
            }
            return .committed
        }
        catch let error as FinalizationError { throw error }
        catch { throw FinalizationError.packagingFailed(detail: Self.plainDetail(error, neededBytes: neededBytes)) }
    }

    private func safePayloadPath(_ path: String) -> Bool { !path.isEmpty && !path.hasPrefix("/") && !path.contains("\\") && !path.contains(":") && !path.split(separator: "/", omittingEmptySubsequences: false).contains { $0.isEmpty || $0 == "." || $0 == ".." } }
}

/// The only production finalization entry point.  Callers must provide the
/// accepted records and immutable bytes resolved from the canonical session;
/// arbitrary payload dictionaries cannot bypass that authority boundary.
public struct CanonicalSessionFinalizationWorkflow: Sendable {
    private let finalizer: SessionFinalizer
    public init(finalizer: SessionFinalizer = SessionFinalizer()) { self.finalizer = finalizer }
    @discardableResult
    public func finalize(layout: SessionStorageLayout, records: [AcceptedCaptureRecord], immutableSourceBytes: [String: Data], manifest: Data, payloads: [String: Data], destination: URL) throws -> FinalizationOutcome {
        let source = try CanonicalFinalizationSource(layout: layout, records: records, immutableSourceBytes: immutableSourceBytes)
        return try finalizer.finalize(source: source, manifest: manifest, payloads: payloads, destination: destination)
    }
}

public struct ScanHistoryEntry: Codable, Sendable, Equatable, Identifiable {
    public let id: String
    public let packageName: String
    public let packageType: PackageType?
    public let date: Date?
    public let previewPath: String?
    public let exportState: String
    public let degradedReason: String?
    public let partRole: ScanPartRole?
    public init(id: String, packageName: String, packageType: PackageType?, partRole: ScanPartRole? = nil, date: Date?, previewPath: String?, exportState: String, degradedReason: String? = nil) { self.id = id; self.packageName = packageName; self.packageType = packageType; self.partRole = partRole; self.date = date; self.previewPath = previewPath; self.exportState = exportState; self.degradedReason = degradedReason }
}
public struct ScanHistoryIndex: Sendable, Equatable {
    public init() {}
    public func sorted(_ entries: [ScanHistoryEntry]) -> [ScanHistoryEntry] { entries.sorted { ($0.date ?? .distantPast, $0.id) > ($1.date ?? .distantPast, $1.id) } }
    public func degraded(id: String, reason: String) -> ScanHistoryEntry { ScanHistoryEntry(id: id, packageName: "Unavailable scan", packageType: nil, date: nil, previewPath: nil, exportState: "unavailable", degradedReason: reason) }
}

public enum SessionFinalizationState: String, Codable, Sendable, Equatable { case inProgress = "in_progress", exported }
public struct SessionFinalizationRecord: Codable, Sendable, Equatable {
    public let sessionID: String
    public let state: SessionFinalizationState
    public let packagePath: String?
    public let packageBytes: Int?
    public let packageSHA256: String?
    public init(sessionID: String, state: SessionFinalizationState, packagePath: String? = nil, packageBytes: Int? = nil, packageSHA256: String? = nil) {
        self.sessionID = sessionID
        self.state = state
        self.packagePath = packagePath
        self.packageBytes = packageBytes
        self.packageSHA256 = packageSHA256
    }
}

public actor LocalScanHistoryStore {
    private let root: URL
    private let fileManager: FileManager
    public init(root: URL, fileManager: FileManager = .default) { self.root = root; self.fileManager = fileManager }
    public nonisolated var rootURL: URL { root }
    public func load() -> [ScanHistoryEntry] {
        guard let directories = try? fileManager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey]) else { return [] }
        let index = ScanHistoryIndex()
        let sessions = directories.filter { $0.hasDirectoryPath && SessionStorageLayout(root: root, sessionID: $0.lastPathComponent).hasSessionStructure(fileManager: fileManager) }
        return index.sorted(sessions.map { directory in
            let id = directory.lastPathComponent
            let layout = SessionStorageLayout(root: root, sessionID: id)
            guard let metadata = try? Data(contentsOf: layout.metadata), let draft = try? JSONDecoder().decode(NewScanDraft.self, from: metadata) else { return index.degraded(id: id, reason: "corrupt_metadata") }
            let preview = previewThumbnail(layout: layout)
            let finalizationURL = directory.appendingPathComponent("finalization.json")
            let finalizationData = try? Data(contentsOf: finalizationURL)
            let finalization = finalizationData.flatMap { try? JSONDecoder().decode(SessionFinalizationRecord.self, from: $0) }
            if finalizationData != nil && finalization == nil { return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: preview?.path, exportState: "corrupt", degradedReason: "corrupt_finalization") }
            if let finalization, finalization.sessionID != id { return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: preview?.path, exportState: "corrupt", degradedReason: "invalid_finalization_identity") }
            guard let preview else { return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: nil, exportState: finalization?.state.rawValue ?? "in_progress", degradedReason: "missing_preview") }
            guard let finalization else { return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: preview.path, exportState: "in_progress") }
            if finalization.state == .exported {
                guard let packagePath = finalization.packagePath, fileManager.fileExists(atPath: packagePath), (try? URL(fileURLWithPath: packagePath).resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else {
                    return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: preview.path, exportState: "corrupt", degradedReason: "missing_exported_package")
                }
            }
            return ScanHistoryEntry(id: id, packageName: draft.packageName, packageType: draft.packageType, partRole: draft.role, date: draft.createdAt, previewPath: preview.path, exportState: finalization.state.rawValue)
        })
    }

    /// The history thumbnail: an existing `previews/*.jpg`, otherwise one derived (downsampled,
    /// never replacing the source) from the session's first accepted photo. Nil only when the
    /// session has no decodable accepted photo yet.
    private func previewThumbnail(layout: SessionStorageLayout) -> URL? {
        if let existing = (try? fileManager.contentsOfDirectory(at: layout.previews, includingPropertiesForKeys: nil))?.first(where: { ["jpg", "jpeg"].contains($0.pathExtension.lowercased()) }) { return existing }
        #if canImport(ImageIO)
        guard let first = SessionPhotoIndex.items(layout: layout).first, let source = CGImageSourceCreateWithURL(first.sourceURL as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 240]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        // Same name as SourceIntegrity.derivativePath, so deleting that photo removes it too.
        let target = layout.previews.appendingPathComponent("\(first.id)-thumbnail.jpg")
        try? fileManager.createDirectory(at: layout.previews, withIntermediateDirectories: true)
        guard let destination = CGImageDestinationCreateWithURL(target as CFURL, "public.jpeg" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(destination, image, nil)
        return CGImageDestinationFinalize(destination) ? target : nil
        #else
        return nil
        #endif
    }
}

public enum DeletionError: Error, Sendable, Equatable { case confirmationRequired, outsideRoot, symlinkEscape, nonAuthoritative, partialFailure }
public struct SessionDeletionPlan: Sendable, Equatable {
    public let root: URL
    public let session: URL
    public let sessionID: String
    public let authoritative: Bool
    public let candidateDisposition: ResumeDisposition?
    public init(root: URL, session: URL) { self.root = root.standardizedFileURL; self.session = session.standardizedFileURL; self.sessionID = session.lastPathComponent; self.authoritative = false; self.candidateDisposition = nil }
    public init(root: URL, candidate: SessionResumeCandidate) { self.root = root.standardizedFileURL; self.session = root.appendingPathComponent(candidate.id, isDirectory: true).standardizedFileURL; self.sessionID = candidate.id; self.authoritative = true; self.candidateDisposition = candidate.disposition }
    public func validate(confirmed: Bool, fileManager: FileManager = .default) throws {
        guard confirmed else { throw DeletionError.confirmationRequired }
        let rootPath = root.resolvingSymlinksInPath().path
        let sessionPath = session.resolvingSymlinksInPath().path
        guard sessionPath != rootPath, sessionPath.hasPrefix(rootPath + "/") || sessionPath.hasPrefix(rootPath + "\\") else { throw DeletionError.outsideRoot }
        guard !sessionID.isEmpty, sessionID == session.lastPathComponent, sessionID.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }) else { throw DeletionError.outsideRoot }
        guard authoritative else { throw DeletionError.nonAuthoritative }
        guard candidateDisposition == .resumable else { throw DeletionError.outsideRoot }
        guard sessionPath == session.path else { throw DeletionError.symlinkEscape }
        if let enumerator = fileManager.enumerator(at: session, includingPropertiesForKeys: [.isSymbolicLinkKey], options: []) {
            for case let url as URL in enumerator where (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == true { throw DeletionError.symlinkEscape }
        }
    }
}

public struct DeletionReport: Sendable, Equatable { public let sessionID: String; public let removedPaths: [String]; public let failures: [String]; public init(sessionID: String, removedPaths: [String], failures: [String]) { self.sessionID = sessionID; self.removedPaths = removedPaths; self.failures = failures } }
public actor SafeSessionDeleter {
    private let fileManager: FileManager
    private let failureInjector: (@Sendable (String) -> Bool)?
    /// Pickup folder holding `<sessionID>.packscan` copies (see ProductionScanFinalizeAction).
    private let pickupDirectory: URL?
    public init(fileManager: FileManager = .default, failureInjector: (@Sendable (String) -> Bool)? = nil, pickupDirectory: URL? = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first) { self.fileManager = fileManager; self.failureInjector = failureInjector; self.pickupDirectory = pickupDirectory }
    public func delete(plan: SessionDeletionPlan, confirmed: Bool) throws {
        let report = try deleteDetailed(plan: plan, confirmed: confirmed)
        if !report.failures.isEmpty { throw DeletionError.partialFailure }
    }
    public func deleteDetailed(plan: SessionDeletionPlan, confirmed: Bool, historyIndex: URL? = nil) throws -> DeletionReport {
        try plan.validate(confirmed: confirmed, fileManager: fileManager)
        guard fileManager.fileExists(atPath: plan.session.path) else { return DeletionReport(sessionID: plan.sessionID, removedPaths: [], failures: ["missing_session"]) }
        var removed: [String] = []; var failures: [String] = []
        if failureInjector?(plan.session.path) == true { failures.append(plan.session.path) }
        else { do { try fileManager.removeItem(at: plan.session); removed.append(plan.session.path) } catch { failures.append(plan.session.path) } }
        // The Files/USB pickup copy holds every scan photo: it goes with the session.
        if let pickup = pickupDirectory?.appendingPathComponent("\(plan.sessionID).packscan"), fileManager.fileExists(atPath: pickup.path) {
            do { try fileManager.removeItem(at: pickup); removed.append(pickup.path) } catch { failures.append(pickup.path) }
        }
        let historyURL = historyIndex ?? plan.root.appendingPathComponent("history.json")
        if fileManager.fileExists(atPath: historyURL.path) {
            do {
                let entries = try JSONDecoder().decode([ScanHistoryEntry].self, from: Data(contentsOf: historyURL)).filter { $0.id != plan.sessionID }
                if failureInjector?(historyURL.path) == true { throw DeletionError.partialFailure }
                try JSONEncoder().encode(entries).write(to: historyURL, options: .atomic)
                removed.append(historyURL.path)
            } catch { failures.append(historyURL.path) }
        }
        return DeletionReport(sessionID: plan.sessionID, removedPaths: removed, failures: failures)
    }
}

public enum NewScanActionCoordinator {
    @discardableResult
    public static func start(workflow: inout NewScanWorkflowModel, name: String, type: PackageType, mode: CaptureModeID, notes: String, presetID: PackagingPresetID? = nil, preflight: ScanPreflightResult? = nil, treatmentMode: TransparentTreatmentMode? = nil, partRole: ScanPartRole = .assembled, onStart: (NewScanDraft) -> Void) -> Bool {
        guard let draft = workflow.start(name: name, type: type, mode: mode, notes: notes, presetID: presetID, preflight: preflight, treatmentMode: treatmentMode, partRole: partRole) else { return false }
        onStart(draft)
        return true
    }
    public static func cancel(workflow: inout NewScanWorkflowModel) { workflow.cancel() }
}

/// One accepted capture shown in the session photo viewer.
public struct SessionPhotoItem: Sendable, Equatable, Identifiable {
    public let id: String
    public let sequence: Int
    public let sourceURL: URL
    public let label: String
    public init(id: String, sequence: Int, sourceURL: URL, label: String) { self.id = id; self.sequence = sequence; self.sourceURL = sourceURL; self.label = label }
}

public enum SessionPhotoIndex {
    /// The session's accepted captures (in state.acceptedIDs, with a record and an existing
    /// source) in sequence order, labelled with ring/wedge when an orbit observation exists.
    public static func items(layout: SessionStorageLayout) -> [SessionPhotoItem] {
        let fileManager = FileManager.default
        guard let stateData = try? Data(contentsOf: layout.state), let state = try? JSONDecoder().decode(PersistedSessionState.self, from: stateData) else { return [] }
        let accepted = Set(state.acceptedIDs)
        let context = (try? Data(contentsOf: layout.m04Context)).flatMap { try? JSONDecoder().decode(M04ScanContext.self, from: $0) }
        let observations = context?.orbitCoverage?.observations ?? []
        let files = (try? fileManager.contentsOfDirectory(at: layout.photoRecords, includingPropertiesForKeys: nil)) ?? []
        let records = files.filter { $0.pathExtension == "json" }.compactMap { url -> AcceptedCaptureRecord? in
            guard let data = try? Data(contentsOf: url) else { return nil }
            return try? JSONDecoder().decode(AcceptedCaptureRecord.self, from: data)
        }
        return records
            .filter { accepted.contains($0.captureID) && fileManager.fileExists(atPath: layout.images.appendingPathComponent($0.sourceFilename).path) }
            .sorted { $0.sequence < $1.sequence }
            .map { record in
                let sector = observations.last { $0.captureID == record.captureID && $0.status == "available" }?.sector
                let position = sector.map { " · \(OrbitGuidance.shortName(ringID: $0.ringID)) wedge \($0.azimuthIndex + 1)" } ?? ""
                return SessionPhotoItem(id: record.captureID, sequence: record.sequence, sourceURL: layout.images.appendingPathComponent(record.sourceFilename), label: "#\(record.sequence + 1)\(position)")
            }
    }
}

#if canImport(SwiftUI)
import SwiftUI
#if canImport(UIKit)
import UIKit
#endif
#if canImport(ImageIO)
import ImageIO
#endif
public struct NewScanWizard: View {
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var packageType: PackageType = .bottle
    @State private var mode: CaptureModeID = .freehand
    @State private var notes = ""
    @State private var presetID: PackagingPresetID = .matteHDPE
    @State private var showProtocol = false
    @State private var protocolAcknowledged = false
    @State private var transparentTreatment: TransparentTreatmentMode = .none
    @State private var partRole: ScanPartRole = .assembled
    @State private var validationMessage: String?
    @State private var workflow = NewScanWorkflowModel()
    public let admission: CaptureAdmissionController
    public let readiness: ScanRuntimeReadiness
    public let onStart: (NewScanDraft) -> Void
    public init(admission: CaptureAdmissionController = CaptureAdmissionController(), readiness: ScanRuntimeReadiness = .unavailable, onStart: @escaping (NewScanDraft) -> Void) { self.admission = admission; self.readiness = readiness; self.onStart = onStart }
    public var body: some View {
        Form {
            TextField("Package name", text: $name)
            // PL-0482: one package = six scans (closure, body, assembled; each upright and upside down).
            // All roles visible as rows (no menu): one tap, and each row has a stable identifier.
            Section("Scan role") {
                ForEach(ScanPartRole.allCases, id: \.self) { role in
                    Button { partRole = role } label: {
                        HStack {
                            Text(role.displayName).foregroundStyle(.primary)
                            Spacer()
                            if role == partRole { Image(systemName: "checkmark").foregroundStyle(.tint) }
                        }
                    }
                    .accessibilityIdentifier("scanRole.\(role.rawValue)")
                    .accessibilityAddTraits(role == partRole ? .isSelected : [])
                }
            }
            Text(partRole == .bodyInterior ? "Lid off, emptied and clean. Photos from steep above (60°, 70°, 80°) into the opening; light the inside evenly and avoid glare." : "Scan every part upright and upside down so the model has no holes: closure, body, assembled.")
                .font(.caption).foregroundStyle(.secondary)
            Picker("Package type", selection: $packageType) { ForEach(PackageType.allCases, id: \.self) { Text($0.rawValue.capitalized).tag($0) } }
            Picker("Capture mode", selection: $mode) { ForEach(CaptureModeID.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
            Picker("Packaging preset", selection: $presetID) { ForEach(PackagingPresetID.allCases, id: \.self) { Text(PackagingPresetCatalog.preset(for: $0).displayName).tag($0) } }
            if presetID == .transparent {
                Picker("Transparent preparation treatment", selection: $transparentTreatment) { ForEach(TransparentTreatmentMode.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                Text("Treatment is operator-selected and not physical verification. None cannot be represented as treated.").font(.caption).foregroundStyle(.orange)
            }
            Button("Review Capture Protocol") { showProtocol = true }
            TextField("Notes (optional)", text: $notes, axis: .vertical)
            if let validationMessage { Text(validationMessage).foregroundStyle(.red).accessibilityAddTraits(.isStaticText) }
            // Borderless: in a Form row the default style fires every button in the row on a
            // single tap, so "Start" also ran "Cancel" and dismissed the wizard (device run).
            HStack {
                Button("Cancel") { NewScanActionCoordinator.cancel(workflow: &workflow); dismiss() }
                    .buttonStyle(.borderless)
                Spacer()
                Button("Start") {
                    if partRole == .bodyInterior && presetID == .turntable { validationMessage = "Body interior is photographed by hand from above. Choose a preset other than Turntable."; return }
                    showProtocol = true
                }
                    .buttonStyle(.borderless)
            }
        }.navigationTitle("New Scan")
        .sheet(isPresented: $showProtocol) {
            NavigationStack {
                CaptureProtocolView(preset: PackagingPresetCatalog.preset(for: presetID, role: partRole)) { acknowledged in
                    protocolAcknowledged = acknowledged
                    showProtocol = false
                    let preset = PackagingPresetCatalog.preset(for: presetID, role: partRole)
                    let selectedTreatment = presetID == .transparent ? transparentTreatment : nil
                    if presetID == .transparent && !TransparentPreparationEvaluation(acknowledged: acknowledged, treatment: transparentTreatment).mayStart {
                        validationMessage = "Transparent preparation acknowledgement and a non-none treatment are required."
                        return
                    }
                    let preflight = ScanSuitabilityPreflight.evaluate(ScanPreflightInput(preset: preset, admission: admission, cameraReady: readiness.cameraReady, sessionReady: readiness.sessionReady, storageAvailable: readiness.storageAvailable, calibration: readiness.calibration, preparationAcknowledged: acknowledged, environmentGuidanceAcknowledged: acknowledged, transparentTreatment: transparentTreatment))
                    guard preflight.canStart else {
                        validationMessage = preflight.issues.filter { $0.severity == .blocker }.map(\.message).joined(separator: " ")
                        return
                    }
                    if NewScanActionCoordinator.start(workflow: &workflow, name: name, type: packageType, mode: mode, notes: notes, presetID: presetID, preflight: preflight, treatmentMode: selectedTreatment, partRole: partRole, onStart: onStart) { dismiss() }
                    else if case .validationFailed(let message) = workflow.state { validationMessage = "Cannot start scan: \(message)" }
                }
            }
        }
    }
}

public struct AcceptedFrameGalleryView: View {
    @State private var entries: [GalleryEntry] = []
    @State private var message: String?
    @State private var deleteTarget: GalleryEntry?
    private let store: SessionGalleryStore
    public let onRetake: ((GalleryEntry) async throws -> RetakeCapturePayload)?
    public init(store: SessionGalleryStore, onRetake: ((GalleryEntry) async throws -> RetakeCapturePayload)? = nil) { self.store = store; self.onRetake = onRetake }
    public var body: some View {
        List(entries) { entry in
            HStack {
                if let previewPath = entry.previewPath, FileManager.default.fileExists(atPath: previewPath), let image = UIImage(contentsOfFile: previewPath) { Image(uiImage: image).resizable().scaledToFit().frame(width: 64, height: 64) }
                else { Image(systemName: "photo.badge.exclamationmark").frame(width: 64, height: 64) }
                VStack(alignment: .leading) { Text(entry.id); Text(entry.status).font(.caption).foregroundStyle(entry.status == "accepted" ? Color.secondary : Color.orange) }
                Spacer()
                Button("Retake") {
                    guard let onRetake else { message = "Retake is unavailable for \(entry.id)."; return }
                    Task {
                        do {
                            let replacement = try await onRetake(entry)
                            try await store.retake(replacing: entry.id, source: replacement.source, record: replacement.record, metadata: replacement.metadata)
                            entries = try await store.load()
                        } catch { message = "Retake failed; no state was accepted." }
                    }
                }
                .buttonStyle(.borderless)
                // Borderless: otherwise a tap on Retake also opens the Delete confirmation.
                Button("Delete", role: .destructive) { deleteTarget = entry }.buttonStyle(.borderless)
            }
        }.overlay { if let message { Text(message).foregroundStyle(.red) } }.confirmationDialog("Delete this accepted frame?", isPresented: Binding(get: { deleteTarget != nil }, set: { if !$0 { deleteTarget = nil } }), titleVisibility: .visible, presenting: deleteTarget) { entry in
            Button("Delete \(entry.id)", role: .destructive) { Task { do { try await store.delete(id: entry.id, confirmed: true); entries = try await store.load() } catch { message = "Delete failed; no state was accepted." } } }
        }.task { do { entries = try await store.load() } catch { message = "Gallery data is unavailable." } }
            .navigationTitle("Accepted Frames")
    }
}

public struct RetakeCapturePayload: Sendable {
    public let source: Data
    public let record: AcceptedCaptureRecord
    public let metadata: Data
    public init(source: Data, record: AcceptedCaptureRecord, metadata: Data) { self.source = source; self.record = record; self.metadata = metadata }
}

public struct SessionResumeView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var candidates: [SessionResumeCandidate] = []
    private let discovery: SessionDiscoveryService
    public let onResume: (SessionResumeCandidate) -> Void
    public let onDiscard: (SessionResumeCandidate) -> Void
    public init(root: URL, onResume: @escaping (SessionResumeCandidate) -> Void, onDiscard: @escaping (SessionResumeCandidate) -> Void) {
        discovery = SessionDiscoveryService(root: root); self.onResume = onResume; self.onDiscard = onDiscard
    }
    public var body: some View {
        List(candidates) { candidate in
            VStack(alignment: .leading) {
                Text(candidate.draft?.packageName ?? candidate.id)
                switch candidate.disposition {
                case .resumable:
                    // Borderless: otherwise one tap on Resume also runs Discard and deletes the session.
                    Button("Resume") { onResume(candidate); dismiss() }.buttonStyle(.borderless)
                    Button("Discard") { onDiscard(candidate); dismiss() }.buttonStyle(.borderless).foregroundStyle(.red)
                case .blocked(let reason): Text("Blocked: \(reason)").foregroundStyle(.red)
                case .discardRequired: Text("Discard required").foregroundStyle(.orange)
                }
            }
        }.task { candidates = await discovery.discover() }.navigationTitle("Resume Scan")
    }
}

public struct LocalScanHistoryView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var sync = PairedSyncService.shared
    @State private var entries: [ScanHistoryEntry] = []
    @State private var showShare = false
    @State private var transferSelection: FinalizedTransferSelection?
    @State private var finalizationMessage: String?
    @State private var finalizingIDs: Set<String> = []
    @State private var photoSession: PhotoSessionSelection?
    @StateObject private var shareCoordinator = PackScanSharePresentationCoordinator()
    private let store: LocalScanHistoryStore
    private let onFinalized: (@MainActor (String) -> Void)?
    public init(root: URL, onFinalized: (@MainActor (String) -> Void)? = nil) { store = LocalScanHistoryStore(root: root); self.onFinalized = onFinalized }
    public var body: some View {
        List {
            let checklist = LocalScanHistoryView.partChecklist(entries)
            if !checklist.isEmpty {
                Section("Part scans per package name") {
                    ForEach(checklist, id: \.self) { Text($0).font(.caption) }
                }
            }
            ForEach(entries) { entry in
            // Two lines: thumbnail + name/status on top, actions below, so nothing is squeezed.
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 12) {
                    Group {
                        if let path = entry.previewPath, let image = UIImage(contentsOfFile: path) { Image(uiImage: image).resizable().scaledToFill() }
                        else { Image(systemName: entry.degradedReason == nil ? "photo" : "exclamationmark.triangle").font(.title2).foregroundStyle(.secondary) }
                    }
                    .frame(width: 56, height: 56).background(Color.gray.opacity(0.15)).clipShape(RoundedRectangle(cornerRadius: 6))
                    VStack(alignment: .leading, spacing: 2) {
                        Text(entry.packageName).font(.headline)
                        if let role = entry.partRole { Text(role.displayName).font(.subheadline).accessibilityIdentifier("scanRole.\(entry.packageName)") }
                        Text(LocalScanHistoryView.stateText(entry.exportState)).font(.subheadline).foregroundStyle(.secondary)
                        if let reason = entry.degradedReason { Text("Problem: \(reason.replacingOccurrences(of: "_", with: " "))").foregroundStyle(.orange).font(.caption) }
                        // PL-0452 delivery status: queued / sending x% / delivered / failed + reason.
                        if let item = sync.items[entry.id] {
                            Text(item.statusText).font(.caption).foregroundStyle(item.state == .failed ? Color.red : Color.secondary)
                                .accessibilityIdentifier("syncStatus.\(entry.packageName)")
                        }
                    }
                }
                HStack(spacing: 18) {
                    // Read-only view of the accepted photos kept in the app's session folder.
                    Button("View photos") { photoSession = PhotoSessionSelection(id: entry.id) }.buttonStyle(.borderless)
                    if entry.exportState == SessionFinalizationState.exported.rawValue {
                        // Borderless so each button in this List row handles only its own tap.
                        Button("Share") { presentShare(for: entry) }.buttonStyle(.borderless)
                        // Paired once: queue for automatic delivery; otherwise pair first.
                        Button("Send to PackLab") {
                            if let record = finalizationRecord(for: entry), sync.enqueue(record) { return }
                            presentTransfer(for: entry)
                        }.buttonStyle(.borderless)
                    } else if entry.exportState == SessionFinalizationState.inProgress.rawValue || entry.degradedReason == "missing_exported_package" {
                        // A finalized scan whose package went missing can be finalized again (rebuilt).
                        Button("Finalize") {
                            finalizingIDs.insert(entry.id)
                            Task {
                                defer { finalizingIDs.remove(entry.id) }
                                do {
                                    let result = try await ProductionScanFinalizeAction(root: store.rootURL).finalizeReportingOutcome(sessionID: entry.id)
                                    onFinalized?(entry.id)
                                    // Paired phones deliver every finalized scan without further taps (deduplicated if already sent).
                                    sync.enqueue(result.record)
                                    finalizationMessage = result.outcome == .alreadyFinalized ? "Already finalized" : nil
                                    entries = await store.load()
                                } catch FinalizationError.invalidManifest {
                                    finalizationMessage = "Finalize failed: no accepted photos yet. Take photos with Manual Capture first."
                                } catch { finalizationMessage = "Finalize failed: \(error.localizedDescription)" }
                            }
                        }
                        .buttonStyle(.borderless)
                        .disabled(finalizingIDs.contains(entry.id))
                    }
                }
                .font(.subheadline).lineLimit(1)
            }
            .padding(.vertical, 4)
            }
        }.task { entries = await store.load() }
            .sheet(isPresented: $showShare) { if let share = shareCoordinator.activeShare { PackScanShareSheet(share: share) { completed in shareCoordinator.activityFinished(completed: completed); showShare = false } } }
            .sheet(item: $photoSession) { selection in NavigationStack { SessionPhotoGridView(layout: SessionStorageLayout(root: store.rootURL, sessionID: selection.id)) } }
            .sheet(item: $transferSelection) { selection in NavigationStack { FinalizedTransferWorkflowView(share: selection.share, finalization: selection.finalization) } }
            .overlay(alignment: .bottom) {
                if let finalizationMessage {
                    Text(finalizationMessage).foregroundStyle(finalizationMessage.hasPrefix("Finalize failed") ? Color.red : Color.primary).padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8)).padding()
                }
            }
            .navigationTitle("Scan History")
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
    }
    /// PL-0482: per package name (scans of one package share it), how many of the six outer
    /// part scans exist and which are missing. Unusable scans do not count.
    static func partChecklist(_ entries: [ScanHistoryEntry]) -> [String] {
        let byName = Dictionary(grouping: entries.filter { $0.degradedReason == nil && $0.partRole != nil }, by: \.packageName)
        return byName.keys.sorted().map { name in
            let missing = ScanPartRole.missingOuterScans(present: Set(byName[name]?.compactMap(\.partRole) ?? []))
            let total = ScanPartRole.outerScans.count
            return missing.isEmpty ? "\(name): all \(total) part scans done" : "\(name): \(total - missing.count)/\(total) part scans, missing \(missing.map(\.displayName).joined(separator: ", "))"
        }
    }
    static func stateText(_ state: String) -> String {
        switch state {
        case SessionFinalizationState.exported.rawValue: return "Finalized"
        case SessionFinalizationState.inProgress.rawValue: return "In progress"
        default: return state.replacingOccurrences(of: "_", with: " ").capitalized
        }
    }
    private func finalizationRecord(for entry: ScanHistoryEntry) -> SessionFinalizationRecord? {
        let layout = SessionStorageLayout(root: store.rootURL, sessionID: entry.id)
        guard let data = try? Data(contentsOf: layout.finalization) else { return nil }
        return try? JSONDecoder().decode(SessionFinalizationRecord.self, from: data)
    }
    private func presentShare(for entry: ScanHistoryEntry) {
        let layout = SessionStorageLayout(root: store.rootURL, sessionID: entry.id)
        guard let data = try? Data(contentsOf: layout.finalization), let finalization = try? JSONDecoder().decode(SessionFinalizationRecord.self, from: data), let path = finalization.packagePath else { return }
        shareCoordinator.prepare(url: URL(fileURLWithPath: path), finalization: finalization); showShare = true
    }
    private func presentTransfer(for entry: ScanHistoryEntry) {
        let layout = SessionStorageLayout(root: store.rootURL, sessionID: entry.id)
        guard let data = try? Data(contentsOf: layout.finalization), let finalization = try? JSONDecoder().decode(SessionFinalizationRecord.self, from: data), let path = finalization.packagePath, let share = try? PackScanShareCoordinator().eligiblePackage(at: URL(fileURLWithPath: path), finalization: finalization) else { return }
        transferSelection = FinalizedTransferSelection(share: share, finalization: finalization)
    }
}

public struct PhotoSessionSelection: Identifiable, Sendable, Equatable {
    public let id: String
}

/// Read-only grid of a session's accepted captures (downsampled thumbnails); tap for a
/// full-screen view. Photos stay inside the app; nothing is exported to the Photos library.
public struct SessionPhotoGridView: View {
    private let layout: SessionStorageLayout
    @State private var items: [SessionPhotoItem] = []
    @State private var loaded = false
    @State private var selected: SessionPhotoItem?
    public init(layout: SessionStorageLayout) { self.layout = layout }
    public var body: some View {
        ScrollView {
            if loaded && items.isEmpty { Text("No accepted photos yet.").foregroundStyle(.secondary).padding() }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 104), spacing: 6)], spacing: 6) {
                ForEach(items) { item in
                    Button { selected = item } label: { SessionPhotoThumbnail(item: item) }
                        .buttonStyle(.borderless)
                }
            }
            .padding(6)
        }
        .navigationTitle("Photos (\(items.count))")
        .task { items = SessionPhotoIndex.items(layout: layout); loaded = true }
        .fullScreenCover(item: $selected) { item in SessionPhotoFullScreen(item: item) }
    }
}

struct SessionPhotoThumbnail: View {
    let item: SessionPhotoItem
    @State private var image: Image?
    var body: some View {
        VStack(spacing: 2) {
            ZStack {
                Color.gray.opacity(0.2)
                if let image { image.resizable().scaledToFill() } else { ProgressView() }
            }
            .frame(width: 104, height: 104).clipShape(RoundedRectangle(cornerRadius: 6))
            Text(item.label).font(.caption2).lineLimit(1)
        }
        // ponytail: thumbnails decode on the main actor one visible cell at a time; move to a
        // background decoder if large sessions stutter.
        .task(id: item.id) { image = SessionPhotoIndex.image(at: item.sourceURL, maxPixelSize: 300).map { Image(decorative: $0, scale: 1) } }
    }
}

struct SessionPhotoFullScreen: View {
    let item: SessionPhotoItem
    @Environment(\.dismiss) private var dismiss
    @State private var image: Image?
    var body: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            if let image { image.resizable().scaledToFit().frame(maxWidth: .infinity, maxHeight: .infinity) } else { ProgressView().tint(.white).frame(maxWidth: .infinity, maxHeight: .infinity) }
            Button("Close") { dismiss() }.buttonStyle(.borderedProminent).padding()
        }
        .overlay(alignment: .bottom) { Text(item.label).foregroundStyle(.white).padding() }
        .task(id: item.id) { image = SessionPhotoIndex.image(at: item.sourceURL, maxPixelSize: 2048).map { Image(decorative: $0, scale: 1) } }
    }
}

public extension SessionPhotoIndex {
    /// Downsampled decode via an ImageIO thumbnail, so 12 MP stills stay small in memory.
    static func image(at url: URL, maxPixelSize: Int) -> CGImage? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: maxPixelSize]
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
    }
}

public struct FinalizedTransferSelection: Identifiable {
    public let share: FinalizedPackScanShare
    public let finalization: SessionFinalizationRecord
    public var id: String { share.packageURL.path }
}

/// Production scan-finalize action used by the history workflow. It returns
/// the persisted record only after the canonical package is committed.
public struct ProductionScanFinalizeAction: Sendable {
    private let root: URL
    /// Where a copy of each finalized package is placed for pickup: the app's Documents
    /// folder, which UIFileSharingEnabled exposes in the Files app ("On My iPhone") and over
    /// USB to a PC (Apple Devices file sharing / AFC). Nil disables the copy.
    private let sharedCopyDirectory: URL?
    public init(root: URL, sharedCopyDirectory: URL? = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first) { self.root = root; self.sharedCopyDirectory = sharedCopyDirectory }
    public func finalize(sessionID: String, destination: URL? = nil) async throws -> SessionFinalizationRecord {
        try await finalizeReportingOutcome(sessionID: sessionID, destination: destination).record
    }
    /// As `finalize`, also telling whether the intact committed package was simply kept.
    public func finalizeReportingOutcome(sessionID: String, destination: URL? = nil) async throws -> (record: SessionFinalizationRecord, outcome: FinalizationOutcome) {
        let layout = SessionStorageLayout(root: root, sessionID: sessionID)
        let packageURL = destination ?? root.appendingPathComponent("exports", isDirectory: true).appendingPathComponent("\(sessionID).packscan")
        // Checked before rebuilding payloads so a repeat Finalize does not reread every photo.
        let outcome: FinalizationOutcome
        if SessionFinalizer.intactExport(sessionRoot: layout.sessionRoot, destination: packageURL) != nil { outcome = .alreadyFinalized }
        else { outcome = try await SessionGalleryStore(layout: layout).finalizeCanonicalAcceptedSession(destination: packageURL) }
        guard let data = try? Data(contentsOf: layout.finalization),
              let record = try? JSONDecoder().decode(SessionFinalizationRecord.self, from: data),
              record.sessionID == sessionID,
              record.state == .exported,
              record.packagePath == packageURL.path else { throw FinalizationError.packagingFailed(detail: "the finalization record was not saved") }
        // ponytail: best-effort pickup copy; the committed package and record above stay the
        // authority, so a failed copy is retried by finalizing again, not surfaced as an error.
        if let shared = sharedCopyDirectory {
            let copy = shared.appendingPathComponent(packageURL.lastPathComponent)
            try? FileManager.default.createDirectory(at: shared, withIntermediateDirectories: true)
            try? FileManager.default.removeItem(at: copy)
            try? FileManager.default.copyItem(at: packageURL, to: copy)
            try? FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: copy.path)
        }
        return (record, outcome)
    }
}

public struct SessionDeletionView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var showConfirmation = false
    @State private var errorMessage: String?
    private let plan: SessionDeletionPlan
    private let deleter = SafeSessionDeleter()
    public init(root: URL, candidate: SessionResumeCandidate) { plan = SessionDeletionPlan(root: root, candidate: candidate) }
    public var body: some View {
        VStack(spacing: 16) {
            Text("Delete scan?").font(.title2)
            Text("This permanently removes session \(plan.sessionID), its accepted originals, previews, records, and temporary files.").multilineTextAlignment(.center)
            Button("Delete \(plan.sessionID)", role: .destructive) { showConfirmation = true }
            Button("Cancel") { dismiss() }
            if let errorMessage { Text(errorMessage).foregroundStyle(.red) }
        }.padding().confirmationDialog("Delete this scan?", isPresented: $showConfirmation) { Button("Delete", role: .destructive) { Task { do { let report = try await deleter.deleteDetailed(plan: plan, confirmed: true); if report.failures.isEmpty { dismiss() } else { errorMessage = "Deletion incomplete: \(report.failures.joined(separator: ", "))" } } catch { errorMessage = "Deletion failed: \(error)" } } }; Button("Cancel", role: .cancel) {} }
    }
}
#endif

/// Device block for the PackScan manifest: hardware identifier (e.g. "iPhone17,3") and OS version.
enum PackScanDeviceInfo {
    static var current: [String: String] {
        var info = utsname()
        _ = uname(&info)
        let machine = withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        let model = ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? machine
        let version = ProcessInfo.processInfo.operatingSystemVersion
        return ["platform": "iOS", "model": model.isEmpty ? "unknown" : String(model.prefix(128)), "os_version": "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"]
    }
}
