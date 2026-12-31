import SwiftUI

struct LoginView: View {
    @ObservedObject var model: TVModel
    @State private var server = ""
    @State private var username = ""
    @State private var password = ""

    var body: some View {
        ZStack {
            Backdrop()
            VStack(spacing: 26) {
                Deck("QUONDEX TV", size: 96)
                Deck("Sign in to your Jellyfin server", size: 30).opacity(0.9)
                TextField("Server address", text: $server).keyboardType(.URL)
                    .autocorrectionDisabled().textInputAutocapitalization(.never)
                TextField("User name", text: $username)
                    .autocorrectionDisabled().textInputAutocapitalization(.never)
                SecureField("Password", text: $password)
                if let error = model.signInError {
                    Text(error).font(.system(size: 28, weight: .semibold)).foregroundStyle(.red)
                }
                Button(model.signingIn ? "Signing in…" : "Sign In") {
                    model.signIn(server: server, username: username, password: password)
                }
                .disabled(model.signingIn || username.isEmpty)
            }
            .frame(width: 900)
        }
        .onAppear { if server.isEmpty { server = model.serverAddress } }
    }
}
