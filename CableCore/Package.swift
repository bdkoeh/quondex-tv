// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "CableCore",
    platforms: [.tvOS(.v17), .macOS(.v13), .iOS(.v17)],
    products: [.library(name: "CableCore", targets: ["CableCore"])],
    targets: [
        .target(name: "CableCore"),
        .testTarget(name: "CableCoreTests", dependencies: ["CableCore"]),
    ]
)
