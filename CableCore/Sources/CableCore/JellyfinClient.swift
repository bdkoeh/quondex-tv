import Foundation

/// The few Jellyfin calls the app needs: signing in and the address of a video. It never reports playback,
/// so watching a channel leaves no trace in Jellyfin's watch history.
public struct JellyfinClient {
    public var baseURL: URL
    public var token: String?
    public var deviceID: String
    public var session: URLSession = .shared

    public init(baseURL: URL, token: String? = nil, deviceID: String) {
        self.baseURL = baseURL; self.token = token; self.deviceID = deviceID
    }

    public enum Failure: LocalizedError {
        case http(Int), badAddress
        public var errorDescription: String? {
            switch self {
            case .http(401): return "Jellyfin did not accept the user name or password."
            case .http(let code): return "Jellyfin answered with error \(code)."
            case .badAddress: return "That server address does not look right."
            }
        }
    }

    func request(_ path: String, query: [String: String] = [:], method: String = "GET",
                 body: Data? = nil) throws -> URLRequest {
        guard var parts = URLComponents(url: baseURL.appendingPathComponent(path),
                                        resolvingAgainstBaseURL: false) else { throw Failure.badAddress }
        if !query.isEmpty {
            parts.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = parts.url else { throw Failure.badAddress }
        var req = URLRequest(url: url, timeoutInterval: 30)
        req.httpMethod = method
        var auth = "MediaBrowser Client=\"QUONDEX TV\", Device=\"Apple TV\", DeviceId=\"\(deviceID)\", Version=\"0.1\""
        if let token { auth += ", Token=\"\(token)\"" }
        req.setValue(auth, forHTTPHeaderField: "Authorization")
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return req
    }

    func send<T: Decodable>(_ req: URLRequest, as type: T.Type) async throws -> T {
        let (data, response) = try await session.data(for: req)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else { throw Failure.http(code) }
        return try JSONDecoder().decode(T.self, from: data)
    }

    struct SignInResult: Decodable { var AccessToken: String }

    /// Signs in and returns the access token to keep.
    public func signIn(username: String, password: String) async throws -> String {
        let body = try JSONSerialization.data(withJSONObject: ["Username": username, "Pw": password])
        let req = try request("Users/AuthenticateByName", method: "POST", body: body)
        return try await send(req, as: SignInResult.self).AccessToken
    }

    /// Whether Jellyfin still accepts the saved sign-in: false when it says no, nil when it could not be asked.
    public func signInStillGood() async -> Bool? {
        // The same kind of question the app has always asked Jellyfin, cut down to one item.
        guard let req = try? request("Items", query: ["Limit": "1", "Recursive": "true", "IncludeItemTypes": "Series", "EnableImages": "false", "EnableUserData": "false"]),
              let (_, response) = try? await session.data(for: req),
              let code = (response as? HTTPURLResponse)?.statusCode else { return nil }
        if code == 401 { return false }
        return (200..<300).contains(code) ? true : nil
    }

    /// The file exactly as it is on the server: no conversion.
    public func streamURL(episodeID: String) -> URL? {
        guard var parts = URLComponents(url: baseURL.appendingPathComponent("Videos/\(episodeID)/stream"),
                                        resolvingAgainstBaseURL: false) else { return nil }
        parts.queryItems = [URLQueryItem(name: "static", value: "true"),
                            URLQueryItem(name: "api_key", value: token ?? "")]
        return parts.url
    }
}
