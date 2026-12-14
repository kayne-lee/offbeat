import Carbon
import Foundation

/// Zero-dependency macOS global hotkey (⌥⇧O) backed by Carbon `RegisterEventHotKey`.
@MainActor
final class GlobalHotkeyManager {
    static let shared = GlobalHotkeyManager()

    nonisolated private static let signature: OSType = 0x4F464254 // "OFBT"
    nonisolated private static let hotKeyID: UInt32 = 1

    private var hotKeyRef: EventHotKeyRef?
    private var eventHandlerRef: EventHandlerRef?
    private var onTrigger: (@MainActor () -> Void)?

    private init() {}

    func configure(enabled: Bool, onTrigger: @escaping @MainActor () -> Void) {
        self.onTrigger = onTrigger
        setEnabled(enabled)
    }

    func setEnabled(_ enabled: Bool) {
        if enabled {
            register()
        } else {
            unregister()
        }
    }

    func register() {
        guard hotKeyRef == nil else { return }

        var eventType = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard),
            eventKind: UInt32(kEventHotKeyPressed)
        )

        let handlerStatus = InstallEventHandler(
            GetApplicationEventTarget(),
            { _, eventRef, _ -> OSStatus in
                guard let eventRef else { return OSStatus(eventNotHandledErr) }
                var incomingID = EventHotKeyID()
                let paramStatus = GetEventParameter(
                    eventRef,
                    EventParamName(kEventParamDirectObject),
                    EventParamType(typeEventHotKeyID),
                    nil,
                    MemoryLayout<EventHotKeyID>.size,
                    nil,
                    &incomingID
                )
                guard paramStatus == noErr,
                      incomingID.signature == GlobalHotkeyManager.signature,
                      incomingID.id == GlobalHotkeyManager.hotKeyID else {
                    return OSStatus(eventNotHandledErr)
                }
                Task { @MainActor in
                    GlobalHotkeyManager.shared.handleHotKey()
                }
                return noErr
            },
            1,
            &eventType,
            nil,
            &eventHandlerRef
        )
        guard handlerStatus == noErr else { return }

        let id = EventHotKeyID(signature: Self.signature, id: Self.hotKeyID)
        let regStatus = RegisterEventHotKey(
            UInt32(kVK_ANSI_O),
            UInt32(optionKey | shiftKey),
            id,
            GetApplicationEventTarget(),
            0,
            &hotKeyRef
        )
        if regStatus != noErr {
            unregister()
        }
    }

    func unregister() {
        if let hotKeyRef {
            UnregisterEventHotKey(hotKeyRef)
            self.hotKeyRef = nil
        }
        if let eventHandlerRef {
            RemoveEventHandler(eventHandlerRef)
            self.eventHandlerRef = nil
        }
    }

    private func handleHotKey() {
        onTrigger?()
    }
}
