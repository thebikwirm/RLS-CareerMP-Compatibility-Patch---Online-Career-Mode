# CareerMP apps in the RLS 2.8 phone (experimental)

The 0.40 / RLS 2.8.1 build adds six native phone manifests, components and
icons using RLS's discovered phone-app catalog. No stock BeamNG UI source
or RLS App Store source is overwritten. The CareerMP home tile keeps its
existing default placement and provides access to every screen. The five
dedicated apps can also be installed from the RLS phone App Store.

| Screen | Current scope |
|---|---|
| CareerMP | Save active career using the shared RLS manual-save API |
| Online Players | Current server roster and entry point to payments |
| MP Banking | Current RLS balance, incoming-payment preference and confirmed player-to-player transfer requests |
| MP Parties | View members/invites, create party, invite/accept, leave if no reported outstanding vehicle activity |
| MP Dealership | Read-only player listings preview |
| MP Loan Cars | Read-only shared vehicles and loan records |

The legacy CareerMP banking add-on is staged with its balance lookup
pointing to RLS playerAttributes. Its payment flow and cooldown remain
unchanged, using the existing CareerMP payment/server protocol. No new
server-side financial authority or global cross-server wallet is introduced.
Phone controls request actions rather than report transaction success.

The legacy party/shared-vehicle add-on still contains vanilla career
inventory mutation paths. Listing, purchasing, sharing, lending, revoking
and returning cars in these phone pages remain intentionally disabled
until the RLS inventory transaction adapter is implemented and tested.
Legacy widgets are retained; native RLS Marketplace and loaner apps are
unchanged. The old CareerMP Tablet's map/recovery tools are not ported:
the RLS phone already owns its native navigation and recovery interfaces.

## Test

1. Back up an existing career or use a disposable test profile.
2. Stop West and East servers, pull, and run build.bat. The generated RLS
   overlay and patched CareerMPBanking.zip deploy to both servers.
3. Start a server and reconnect with the existing patched BeamMP client.
4. Open the RLS phone. Look for CareerMP on the home screen; the App Store
   should list the five separate apps.
5. Test roster, balance, receiving preference, small payment between two
   test players, and party membership. Confirm outcomes through existing
   backend messages and balances; confirm that saving still works.
6. Inspect the dealership and loan previews without attempting a vehicle
   transaction.

The app discovery schema and existing addon calls were checked against
the available reference source and resource archives. The generated
pages require live testing in the actual RLS 2.8.1 runtime.
