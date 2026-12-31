/// The App Store build runs in a sandbox, so it cannot run or read the agents on this Mac.
/// `EIGHTI_VARIANT=STORE ./build.sh` makes it. Every other build is the one from the website.
enum Variant {
    #if STORE
    static let store = true
    #else
    static let store = false
    #endif
}
