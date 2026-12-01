"""Native RLS phone front ends for the existing CareerMP services.

The RLS phone discovers these JSON manifests and Vue components. Banking and
party membership call existing CareerMP APIs. Vehicle transfer operations are
intentionally read-only until their vanilla-inventory back end is ported.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from zip_utils import write_zip

MANIFEST_DIR = "gameplay/overhaul/phone/apps/"
UI_DIR = "ui/ui-vue/mods/careermp/phone/"
APPS = {
    "careermp-online": ("CareerMP", "CareerMPHome", "home", "Multiplayer career tools and saving"),
    "careermp-players": ("Online Players", "CareerMPPlayers", "players", "Players connected to this server"),
    "careermp-banking": ("MP Banking", "CareerMPBank", "bank", "Send money to other players"),
    "careermp-party": ("MP Parties", "CareerMPParty", "party", "Manage your multiplayer party"),
    "careermp-dealership": ("MP Dealership", "CareerMPDealer", "dealer", "Browse player vehicle listings"),
    "careermp-loans": ("MP Loan Cars", "CareerMPLoans", "loans", "View shared vehicles and vehicle loans"),
}
PHONE_FILES = {MANIFEST_DIR + app_id + ".json" for app_id in APPS} | {
    UI_DIR + component + ".vue" for _, component, _, _ in APPS.values()
} | {UI_DIR + "icons/" + mode + ".svg" for _, _, mode, _ in APPS.values()}

ICONS = {
    "home": ("#325d92", '<path d="M10 24h28M10 16h28M10 32h16"/><circle cx="34" cy="32" r="4"/>'),
    "players": ("#406699", '<circle cx="17" cy="16" r="6"/><circle cx="32" cy="18" r="5"/><path d="M6 36v-3a11 11 0 0 1 22 0v3M28 28a9 9 0 0 1 14 8"/>'),
    "bank": ("#216a51", '<path d="M7 17 24 8l17 9H7m4 5v13m9-13v13m8-13v13m9-13v13M7 40h34"/>'),
    "party": ("#66539b", '<circle cx="24" cy="13" r="6"/><circle cx="11" cy="25" r="5"/><circle cx="37" cy="25" r="5"/><path d="M24 19v10m-7 2 7-4 7 4M5 40v-2a6 6 0 0 1 12 0v2m14 0v-2a6 6 0 0 1 12 0v2"/>'),
    "dealer": ("#a35e2a", '<path d="M9 23l4-10h22l4 10v12H9zM9 23h30M14 29h4m12 0h4M13 35v4m22-4v4"/>'),
    "loans": ("#39767c", '<circle cx="16" cy="18" r="9"/><path d="m22 25 17 16m-7-7 5-5m-1 9 5-5"/>'),
}

VUE = r"""<template>
  <section class="cmp-phone">
    <header><h2>{{ heading }}</h2><p>CareerMP · Current server</p></header>
    <nav v-if="rootPage === 'home'" class="cmp-tabs" aria-label="CareerMP screens">
      <button v-for="tab in tabs" :key="tab.id" :class="{ selected: view === tab.id }"
        @click="switchView(tab.id)">{{ tab.label }}</button>
    </nav>
    <button v-if="rootPage === 'players' && view === 'bank'" class="cmp-back" @click="switchView('players')">Back to online players</button>
    <p v-if="notice" class="cmp-note" role="status">{{ notice }}</p>
    <p v-if="!online" class="cmp-note">Connect to a CareerMP server and activate your career to use these tools.</p>
    <template v-else>
      <div v-if="view === 'home'" class="cmp-panel">
        <h3>Career save</h3><p>Save the active RLS profile. Wait for the game's save confirmation.</p>
        <BngButton :disabled="busy" @click="saveCareer">Save career</BngButton>
      </div>
      <template v-if="view === 'players' || view === 'bank'">
        <div v-if="view === 'bank' && !bank" class="cmp-panel">Banking data unavailable. Check that the CareerMP Banking addon is loaded.</div>
        <template v-else>
          <div v-if="view === 'bank' && bank" class="cmp-panel">
            <h3>Available balance</h3><strong class="cmp-balance">{{ money(bank.balance) }}</strong>
            <BngButton :disabled="busy" @click="toggleReceiving">
              Incoming payments: {{ bank.receiveEnabled ? 'On' : 'Off' }}
            </BngButton>
            <label>Transfer amount ($)<input v-model.number="amount" type="number" min="1" max="999999" step="1"></label>
            <div class="cmp-tabs"><button v-for="preset in [100,1000,5000,10000]" :key="preset" @click="amount=preset">{{ money(preset) }}</button></div>
          </div>
          <h3>Online players ({{ players.length }})</h3>
          <p v-if="!players.length">No players reported yet.</p>
          <div v-for="player in players" :key="player.id" class="cmp-panel cmp-row">
            <div><strong>{{ nameOf(player) }}</strong><small>ID {{ player.id }}{{ player.isSelf ? ' · You' : '' }}</small></div>
            <BngButton v-if="!player.isSelf" :disabled="!bank || busy || (view === 'bank' && !canPay(player))"
              @click="selectPayment(player)">{{ view === 'bank' ? 'Send' : 'Pay' }}</BngButton>
          </div>
          <div v-if="confirmation && view === 'bank'" class="cmp-panel">
            <strong>Send {{ money(confirmation.amount) }} to {{ confirmation.name }}?</strong>
            <BngButton :disabled="busy || !canConfirm" @click="confirmPayment">Confirm payment</BngButton>
            <BngButton @click="confirmation=null">Cancel</BngButton>
          </div>
        </template>
      </template>
      <template v-if="view === 'party'">
        <p v-if="!partyState || !partyState.syncedOnce">Waiting for multiplayer party data.</p>
        <template v-else>
          <div class="cmp-panel" v-if="party">
            <h3>Your party</h3>
            <p v-for="member in list(party.members)" :key="member.name">{{ nameOf(member) }}</p>
            <BngButton :disabled="busy || vehicleActivity" @click="confirmLeave=true">Leave party</BngButton>
            <p v-if="vehicleActivity" class="cmp-note">Resolve existing shared vehicles or loans through the original UI before leaving.</p>
            <div v-if="confirmLeave"><p>Leave your current party?</p><BngButton :disabled="busy || vehicleActivity" @click="leaveParty">Confirm leave</BngButton><BngButton @click="confirmLeave=false">Cancel</BngButton></div>
          </div>
          <BngButton v-else :disabled="busy" @click="partyAction('createParty')">Create party</BngButton>
          <h3>Invitations</h3>
          <p v-if="!list(partyState.invites).length">No pending invitations.</p>
          <div v-for="invite in list(partyState.invites)" :key="invite.fromName" class="cmp-panel cmp-row">
            <span>{{ invite.fromName || 'Unknown player' }}</span>
            <BngButton :disabled="busy || !!party || !invite.fromName" @click="partyAction('acceptInvite',invite.fromName)">Accept</BngButton>
          </div>
          <h3 v-if="party && party.isOwner">Invite players</h3>
          <div v-for="player in inviteablePlayers" :key="player.id" class="cmp-panel cmp-row">
            <span>{{ nameOf(player) }}</span>
            <BngButton :disabled="busy" @click="partyAction('invitePlayer', player.name)">Invite</BngButton>
          </div>
        </template>
      </template>
      <template v-if="view === 'dealer'">
        <p class="cmp-note">Preview only. Listing and buying player vehicles need an RLS-native inventory transaction adapter. NPC listings are still in the RLS Marketplace app.</p>
        <h3>Player listings</h3>
        <p v-if="!partyState || !partyState.syncedOnce">Waiting for server data.</p>
        <p v-else-if="!list(partyState.marketplace?.publicListings).length">No public listings reported.</p>
        <div v-for="item in list(partyState?.marketplace?.publicListings)" :key="item.listingId" class="cmp-panel">
          <strong>{{ vehicleName(item) }}</strong><p>{{ item.sellerName || item.ownerName || '' }} · {{ money(item.askingPrice ?? item.price) }}</p>
        </div>
        <h3>My listings</h3>
        <div v-for="item in list(partyState?.marketplace?.myListings)" :key="item.listingId" class="cmp-panel">
          <strong>{{ vehicleName(item) }}</strong><p>{{ money(item.askingPrice ?? item.price) }}</p>
        </div>
      </template>
      <template v-if="view === 'loans'">
        <p class="cmp-note">Preview only. Granting, returning and revoking vehicle keys will need the RLS inventory adapter.</p>
        <h3>Shared vehicles</h3>
        <p v-if="!partyState || !partyState.syncedOnce">Waiting for server data.</p>
        <div v-for="(item,i) in list(partyState?.sharedVehicles?.own)" :key="'own'+i" class="cmp-panel">{{ vehicleName(item) }} · Yours</div>
        <div v-for="(item,i) in list(partyState?.sharedVehicles?.borrowed)" :key="'borrowed'+i" class="cmp-panel">{{ vehicleName(item) }} · Borrowed</div>
        <h3>Loans given</h3>
        <div v-for="item in list(partyState?.loaners?.given)" :key="item.loanId" class="cmp-panel">{{ vehicleName(item) }} · {{ item.borrowerName }}</div>
        <h3>Loans received</h3>
        <div v-for="item in list(partyState?.loaners?.received)" :key="item.loanId" class="cmp-panel">{{ vehicleName(item) }} · {{ item.ownerName }}</div>
      </template>
    </template>
  </section>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { BngButton } from '@/common/components/base'
import { useBridge } from '@/bridge'

const rootPage = '__PAGE__'
const tabs = [
  {id:'home',label:'Career'}, {id:'players',label:'Players'},
  {id:'bank',label:'Banking'}, {id:'party',label:'Parties'},
  {id:'dealer',label:'Dealership'}, {id:'loans',label:'Loan cars'},
]
const { api } = useBridge()
const view = ref(rootPage)
const heading = computed(() => view.value === 'home' ? 'CareerMP' : tabs.find(t => t.id === view.value)?.label || 'CareerMP')
const online = ref(false), bank = ref(null), partyState = ref(null), roster = ref([])
const amount = ref(100), busy = ref(false), notice = ref('')
const confirmation = ref(null), confirmLeave = ref(false)
let alive = false, timer = null, refreshing = false, refreshAgain = false, epoch = 0
let cooldown = null
const list = value => Array.isArray(value) ? value : value && typeof value === 'object' ? Object.values(value) : []
const players = computed(() => bank.value ? list(bank.value.players) : roster.value)
const party = computed(() => partyState.value?.party || null)
const inviteablePlayers = computed(() => party.value?.isOwner
  ? list(partyState.value?.players).filter(p => !p.isSelf && p.name && !list(party.value.members).some(m => m.name === p.name))
  : [])
const vehicleActivity = computed(() => !!(list(partyState.value?.sharedVehicles?.own).length ||
  list(partyState.value?.sharedVehicles?.borrowed).length || list(partyState.value?.loaners?.given).length ||
  list(partyState.value?.loaners?.received).length))
const money = value => value == null || !Number.isFinite(Number(value)) ? 'Unavailable' :
  Number(value).toLocaleString(undefined, {style:'currency',currency:'USD',maximumFractionDigits:2})
const nameOf = item => item.formattedName || item.formatted_name || item.name || ('Player '+item.id)
const vehicleName = item => item.vehicleName || item.model || 'Vehicle'
const mpActive = 'MPCoreNetwork and MPCoreNetwork.isMPSession and MPCoreNetwork.isMPSession() and overhaul_career_career and overhaul_career_career.isActive and overhaul_career_career.isActive()'

// Use the same raw callback bridge as RLS's phone app catalog. Encode strings
// as UTF-8 byte escapes valid in Lua 5.1; never concatenate unescaped names.
function luaString(value) {
  return '"' + Array.from(new TextEncoder().encode(String(value)), n => '\\' + String(n).padStart(3,'0')).join('') + '"'
}
function runLua(code) {
  return new Promise((resolve,reject) => {
    const timeout = setTimeout(() => reject(new Error('No reply from game')), 5000)
    try { api.engineLua(code, result => { clearTimeout(timeout); resolve(result) }) }
    catch (error) { clearTimeout(timeout); reject(error) }
  })
}
function unpack(value) {
  if (typeof value === 'string') { try { return JSON.parse(value) } catch { return null } }
  return value && typeof value === 'object' ? value : null
}
function switchView(next) {
  if (busy.value) return
  view.value = next; confirmation.value = null; confirmLeave.value = false
  bank.value=null; partyState.value=null; roster.value=[]
  epoch++; refresh()
}
async function refresh() {
  if (!alive) return
  if (refreshing) { refreshAgain = true; return }
  refreshing = true
  const request = epoch, page = view.value
  // Only request the state the open app needs; no permanent background polls.
  const bankNeeded = page === 'bank' || page === 'players'
  const partyNeeded = ['party','dealer','loans'].includes(page)
  const code = '(function() if not ('+mpActive+') then return {online=false} end local r={online=true}; '+
    (bankNeeded ? 'if careerMPBanking and careerMPBanking.getUiState then local ok,v=pcall(careerMPBanking.getUiState); if ok then r.bank=v end end; if MPVehicleGE and MPVehicleGE.getPlayers then local nickname=MPConfig and MPConfig.getNickname and MPConfig.getNickname(); r.roster={}; for _,p in pairs(MPVehicleGE.getPlayers() or {}) do if type(p)=="table" then r.roster[#r.roster+1]={id=p.playerID or p.id,name=p.name,formatted_name=p.formatted_name or p.formattedName or p.name,isSelf=p.name==nickname} end end end; ' : '')+
    (partyNeeded ? 'if careerMPPartySharedVehicles and careerMPPartySharedVehicles.getUiState then local ok,v=pcall(careerMPPartySharedVehicles.getUiState); if ok then r.party=v end end; ' : '')+
    'return r end)()'
  try {
    const data = unpack(await runLua(code))
    if (!alive || request !== epoch) return
    online.value = data?.online === true
    bank.value = online.value ? unpack(data?.bank) : null
    partyState.value = online.value ? unpack(data?.party) : null
    roster.value = online.value ? list(data?.roster) : []
  } catch {
    if (alive && request === epoch) { online.value=false; bank.value=null; partyState.value=null; roster.value=[] }
  } finally {
    refreshing = false
    if (alive && refreshAgain) { refreshAgain=false; refresh() }
  }
}
async function action(module, method, args=[], text='Request sent. Check the in-game notification.') {
  if (!alive || !online.value || busy.value) return false
  // Only these reviewed APIs may be called; no raw inventory, ledger or
  // server-event writes. Lua rechecks the active career before dispatch.
  const allowed = {
    careerMPBanking: ['payPlayer','setReceiveEnabled'],
    careerMPPartySharedVehicles: ['createParty','invitePlayer','acceptInvite','leaveParty'],
    overhaul_career_saveSystem: ['careerMP040Save'],
  }
  if (!allowed[module]?.includes(method)) return false
  const encoded = args.map(v => typeof v === 'string' ? luaString(v) :
    typeof v === 'boolean' ? String(v) : Number.isSafeInteger(v) ? String(v) : 'nil').join(',')
  busy.value = true; notice.value = ''
  try {
    const result = unpack(await runLua('(function() if not ('+mpActive+') or not '+module+' or type('+module+'.'+method+')~="function" then return {ok=false} end local ok,res=pcall('+module+'.'+method+(encoded ? ','+encoded : '')+'); return {ok=ok and res~=false} end)()'))
    if (alive) notice.value = result?.ok === true ? text : 'Request not accepted. Check the game log.'
    return result?.ok === true
  } catch {
    if (alive) notice.value = 'No confirmation received. Check the game before repeating the request.'
    return false
  } finally {
    if (alive) {
      // Retain the banking backend's cooldown and prevent duplicate clicks.
      cooldown = setTimeout(() => { if (alive) { busy.value=false; refresh() } }, 2300)
      refresh()
    }
  }
}
const validAmount = n => Number.isSafeInteger(n) && n >= 1 && n <= 999999
function canPay(player, value=amount.value) {
  return !!(online.value && bank.value && player && !player.isSelf && player.name &&
    bank.value.paymentAllowed === true && validAmount(value) && Number(bank.value.balance) >= value && !busy.value)
}
const canConfirm = computed(() => confirmation.value && canPay(players.value.find(p=>p.name===confirmation.value.name),confirmation.value.amount))
function selectPayment(player) {
  if (view.value === 'players') {
    view.value='bank'; epoch++; refresh()
  }
  if (!validAmount(amount.value)) { notice.value='Enter a whole amount between $1 and $999,999.'; return }
  confirmation.value={name:player.name,amount:amount.value}
}
async function confirmPayment() {
  if (!canConfirm.value) return
  const pending = confirmation.value; confirmation.value=null
  await action('careerMPBanking','payPlayer',[pending.name,pending.amount])
}
function toggleReceiving() { if (bank.value) action('careerMPBanking','setReceiveEnabled',[!bank.value.receiveEnabled]) }
function partyAction(method, ...args) { return action('careerMPPartySharedVehicles',method,args) }
function leaveParty() { if (!vehicleActivity.value) { confirmLeave.value=false; partyAction('leaveParty') } }
function saveCareer() { action('overhaul_career_saveSystem','careerMP040Save',[],'Save requested. Wait for RLS to confirm completion.') }
onMounted(() => { alive=true; refresh(); timer=setInterval(refresh,2500) })
onBeforeUnmount(() => { alive=false; epoch++; clearInterval(timer); clearTimeout(cooldown); confirmation.value=null })
</script>

<style scoped>
.cmp-phone { padding: .8rem; display:flex; flex-direction:column; gap:.6rem; height:100%; box-sizing:border-box; overflow-y:auto; }
.cmp-phone h2 { font-size:1.35rem; margin:0; }
.cmp-phone h3 { font-size:1rem; margin:.25rem 0; }
.cmp-phone p { margin:.25rem 0; }
.cmp-phone header p,.cmp-phone small { opacity:.75; font-size:.78rem; }
.cmp-panel { display:flex; flex-direction:column; gap:.45rem; padding:.65rem; border-radius:.5rem; background:rgba(128,128,128,.16); min-width:0; overflow-wrap:anywhere; }
.cmp-row { flex-direction:row; align-items:center; justify-content:space-between; }
.cmp-row small { display:block; }
.cmp-tabs { display:flex; flex-wrap:wrap; gap:.3rem; }
.cmp-tabs button { border:1px solid rgba(128,128,128,.4); border-radius:.4rem; background:rgba(128,128,128,.15); color:inherit; padding:.4rem .55rem; cursor:pointer; }
.cmp-tabs button.selected { background:#365c91; color:white; }
.cmp-back { color:inherit; background:transparent; border:1px solid rgba(128,128,128,.5); border-radius:.4rem; padding:.5rem; }
.cmp-note { padding:.5rem; border-radius:.35rem; background:rgba(128,128,128,.16); font-size:.82rem; }
.cmp-balance { font-size:1.35rem; }
.cmp-phone label { display:flex; flex-direction:column; gap:.25rem; }
.cmp-phone input { color:inherit; background:rgba(128,128,128,.15); border:1px solid rgba(128,128,128,.5); border-radius:.3rem; padding:.5rem; width:100%; box-sizing:border-box; }
</style>
"""

def phone_entries() -> dict[str, bytes]:
    result = {}
    for index, (app_id, (name, component, mode, description)) in enumerate(APPS.items()):
        icon_path = UI_DIR + "icons/" + mode + ".svg"
        manifest = {
            "id": app_id, "name": name, "icon": ["people", "person", "settings"],
            "iconImage": "/" + icon_path, "component": "/" + UI_DIR + component + ".vue",
            "category": "Multiplayer", "storeTagline": description,
            "storeDescription": description, "unlock": {"type": "careerActive"},
            "defaultPage": 2, "defaultPosition": index,
        }
        if mode == "home":
            # Preserve the existing CareerMP home tile; separate apps are
            # installable without evicting other RLS phone icons.
            manifest["defaultHome"] = {"slot": 15, "required": True}
        result[MANIFEST_DIR + app_id + ".json"] = (json.dumps(manifest, indent=2) + "\n").encode()
        result[UI_DIR + component + ".vue"] = VUE.replace("__PAGE__", mode).encode()
        color, paths = ICONS[mode]
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><rect width="48" height="48" rx="11" fill="{color}"/><g fill="none" stroke="white" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">{paths}</g></svg>'
        result[icon_path] = svg.encode()
    assert set(result) == PHONE_FILES
    return result

def patch_careermp_phone(entries: dict[str, bytes]) -> None:
    for path, data in phone_entries().items():
        if path in entries and entries[path] != data:
            raise RuntimeError("CareerMP phone integration collides with existing file: " + path)
        entries[path] = data
    print("PASS: six native RLS CareerMP phone app manifests, pages and icons")

def patch_banking_source(source: str) -> str:
    """The original banking wrapper checks balance before calling payments."""
    marker = "-- CareerMP040 RLS banking balance"
    if marker in source:
        return source
    old = "career_modules_playerAttributes"
    if source.count(old) != 3 or "local function getMoneyBalance()" not in source:
        raise RuntimeError("CareerMP Banking balance source changed; review before patching")
    return source.replace("local function getMoneyBalance()", marker + "\nlocal function getMoneyBalance()", 1).replace(old, "overhaul_career_economy_playerAttributes")

def patch_staged_banking(path: Path) -> None:
    """Patch the staged ZIP, not the pristine addon resource."""
    module = "lua/ge/extensions/careerMPBanking.lua"
    if not path.is_file():
        print("NOTE: CareerMPBanking.zip missing; phone banking will be unavailable")
        return
    with zipfile.ZipFile(path) as archive:
        names = [i.filename for i in archive.infolist() if not i.is_dir()]
        if len(names) != len(set(names)):
            raise RuntimeError("Duplicate files in CareerMP Banking archive")
        entries = {name: archive.read(name) for name in names}
    if module not in entries:
        raise RuntimeError("CareerMP Banking Lua module missing")
    entries[module] = patch_banking_source(entries[module].decode("utf-8-sig")).encode()
    temporary = path.with_name(path.stem + ".phone-build.tmp")
    try:
        write_zip(temporary, entries, engine="python")
        with zipfile.ZipFile(temporary) as check:
            if check.testzip() or check.read(module) != entries[module]:
                raise RuntimeError("CareerMP Banking patched ZIP validation failed")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print("PASS: CareerMP Banking uses the RLS financial balance")
