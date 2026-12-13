// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Offbeat",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .library(name: "OffbeatCore", targets: ["OffbeatCore"]),
        .executable(name: "Offbeat", targets: ["OffbeatApp"])
    ],
    targets: [
        .target(
            name: "OffbeatCore",
            path: "Sources/OffbeatCore"
        ),
        .executableTarget(
            name: "OffbeatApp",
            dependencies: ["OffbeatCore"],
            path: "Sources/OffbeatApp"
        ),
        .testTarget(
            name: "OffbeatAppTests",
            dependencies: ["OffbeatCore"],
            path: "Tests/OffbeatAppTests"
        )
    ]
)
