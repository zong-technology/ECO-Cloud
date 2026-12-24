import SwiftUI

@main struct ECOApp: App {
    var body: some Scene {
        WindowGroup {
            NavigationStack { CloudWorkspace(engineering: false) }
        }
    }
}
