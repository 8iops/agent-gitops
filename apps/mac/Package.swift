// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "EightI",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "EightI"),
        .testTarget(name: "EightITests", dependencies: ["EightI"]),
    ]
)
