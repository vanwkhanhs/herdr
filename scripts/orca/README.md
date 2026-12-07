# Tu dung layout Orca

Orca khong tu khoi phuc agent sau khi tat may. Herdr thi co
(`resume_agents_on_restore = true`): no luu session-id rieng cho tung pane va
spawn lai Claude dung phien do. Bo script nay bu phan con thieu cho Orca -
**bang cach muon chinh session-id ma Herdr dang giu**.

## Layout duoc dung

Moi project = **mot tab mang ten project**, chia 3 pane:

| Pane | Phien Claude | Vai tro |
|---|---|---|
| `builder` | resume session-id cua pane `builder` ben Herdr | viet/sua code |
| `reviewer` | resume session-id cua pane `reviewer` ben Herdr | review, tach biet voi builder |
| `debug` | khong co | PowerShell thuan |

Herdr khong chay thi lui ve: builder `claude --continue`, reviewer phien moi.

## File

| File | Viec |
|---|---|
| `orca-layout.ps1` | Dung layout. Doc session-id tu `herdr pane list`. |
| `pane.ps1` | Launcher cho tung pane. Dat ten pane, chon resume hay tao moi. |
| `orca-layout-watcher.ps1` | Theo doi Orca, moi lan Orca mo len dung layout mot lan. |
| `install-watcher.ps1` | Dang ky watcher thanh Scheduled Task chay khi dang nhap. |
| `review-relay.ps1` | Stop hook: builder xong -> reviewer review -> bao lai builder. |
| `ngu.ps1` | Lenh `ngu` trong pane debug: cho project ngu (thay nut Sleep khi remote). |
| `orca-rpc.py` | Goi 1 RPC cua runtime Orca dang chay (`ui.get`, `ui.set`...) - doi trang thai UI khong can tat Orca. |
| `orca-groups.py` | Xep project vao nhom sidebar theo `PLAN` (Kztek_Firmwave / Linux_SoC / Tools / Hardware). Chay o CA laptop va kztek-build. |

## Dung

```powershell
.\install-watcher.ps1              # bat tu dong (chay 1 lan la xong)
.\install-watcher.ps1 -Uninstall   # tat

.\orca-layout.ps1                  # dung tay ngay bay gio
.\orca-layout.ps1 -Project KZ_E02  # chi mot project
.\orca-layout.ps1 -DryRun          # xem se lam gi, khong goi Orca
```

Log watcher: `%LOCALAPPDATA%\orca-layout-watcher.log`

## Them project

Them mot dong vao mang `$Projects` dau file `orca-layout.ps1`:

```powershell
@{ Name = 'ten-hien-thi'; Path = 'E:/duong/dan/project' }
```

`Path` phai trung chinh xac `worktreePath` ma Orca bao cao
(`orca terminal list --json`), dung dau `/`. Muon co lich su thi project do
phai co space tuong ung ben Herdr voi pane dat ten `builder` / `reviewer`.

Sau khi sua danh sach phai khoi dong lai watcher (no doc `$Projects` luc bat dau) -
Orca dang chay thi watcher nhan lay, khong cho ngu project nao:

```powershell
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  ? CommandLine -like '*orca-layout-watcher*' | % { Stop-Process -Id $_.ProcessId -Force }
Start-ScheduledTask -TaskName OrcaLayoutWatcher
```

**Project ten tieng Viet / kieu folder** (vd `Cam báo trống`, them 09/11/2026):
- `orca-layout.ps1` phai luu **UTF-8 co BOM**. PowerShell 5.1 doc file khong BOM theo
  ANSI 1252 -> ten va duong dan sai. Sua bang editor nho giu BOM.
- Watcher chay an o trang ma console 437; Orca CLI ghi UTF-8 -> cac script dat
  `[Console]::OutputEncoding` = UTF-8, khong thi duong dan co dau khong khop.
- Project Orca tao tu thu muc thuong (`kind: folder`, khong phai git) bao `worktreePath`
  dang `E:\a\b`; project git bao `E:/a/b`. Script chuan hoa ve `/` truoc khi so.
- Khong phai git -> `review-relay.ps1` tu thoat, vong review tu dong khong chay;
  reviewer van mo nhung chi dung tay.
- Phien gan nhat cua thu muc dang chay **nen** (`claude --bg` / dispatch tu `claude agents`)
  thi `claude --continue` bao "most recent conversation is running in the background" roi
  thoat -> builder chi con shell (do that 10/11/2026). `pane.ps1` nay tim phien nen dang song
  cung thu muc (`claude agents --json`, ~0,4 s) va `claude attach` vao no.
- Lan dau them: terminal Claude nguoi dung tu mo truoc do khong mang ten vai tro,
  nen lan bam project ke tiep watcher dong no va dung 3 pane; builder `--continue`
  lay lai phien gan nhat cua thu muc.

## Nam cho da sai that

1. **Lenh khoi dong dai bi Orca cat cut.** Khi khoi dong lai, Orca **go lai**
   lenh khoi dong vao shell chu khong chay sach. Chuoi dai bi cat giua chung -
   da gap: `$env:CLAUDE_CODE_DISABLE_TERMINAL_TITL` cut o day, keo theo mat ten
   pane va chay nham lenh. Vi vay moi logic nam trong `pane.ps1`, lenh Orca luu
   chi la mot loi goi ngan.

2. **Dung ghim `claude --resume <id>` cung vao lenh khoi dong.** Session-id doi
   theo thoi gian; lan sau Orca go lai se bao `No conversation found with session
   ID: ...`. Phai lay id moi tu Herdr o thoi diem dung layout.

3. **Ten tab va ten pane la hai thu khac nhau.** `orca terminal rename` doi ten
   **ca tab** - mot tab chi co mot ten du chua 3 pane. Ten tung pane phai do
   chinh tien trinh dat: `$host.UI.RawUI.WindowTitle` kem
   `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` de Claude khong ghi de bang chu de
   hoi thoai.

4. **PowerShell 5.1 lam hong nhay kep** khi truyen chuoi sang file exe. Chuoi
   gui cho `orca.exe` chi dung nhay don.

5. **`claude --session-id <uuid>` khong dung lai duoc id cu** - lan hai bao
   `Session ID ... is already in use.`. Muon noi tiep phai la `--resume`.

## An toan

Chi bo qua khi layout **thuc su lanh**: du ba pane dung ten builder/reviewer/debug
VA co agent chay. Thieu mot trong hai la dung lai.

Hai dieu kien chu khong mot, vi ca hai deu da tung sai:

- Chi xet **so pane** -> sau khi bat may lai, Orca khoi phuc du tab nhung do la
  shell trong, script bo qua, khong project nao co Claude.
- Chi xet **co agent** -> Orca van bao agentIdentity=claude cho pane khoi phuc
  hong (lenh bi cat cut, ten pane ve `* Claude Code`), script bo qua va de
  nguyen trang thai hong.

Ten pane la bang chung tin cay vi chi `pane.ps1` moi dat duoc dung ba ten do.

Che do quyen (`auto mode` / `bypass permissions`) di theo phien duoc resume,
khong phai theo `settings.json`.

## Luot don pane khoi phuc muon

Orca khoi phuc mot so tab **cham hon** luc watcher dung layout, nen chung hien ra
sau va thanh pane thua - da gap 2 lan chi trong mot lan reset.

Watcher vi vay chay hai luot moi lan Orca mo:

1. Dung layout (ngay khi runtime ready + 12 giay).
2. Doi 60 giay roi chay lai voi `-Prune`: project nao da lanh thi dong moi pane
   khong mang dung mot trong ba ten `builder` / `reviewer` / `debug`.

Chay tay cung duoc: `.\orca-layout.ps1 -Prune`. Khong co `-Prune` thi khong bao
gio dong pane thua - de khi can mo them terminal trong project ma khong bi don.

## Project khong can du ba pane

Mac dinh moi project duoc dung `builder` + `reviewer` + `debug`. Project nao chi
can mot phan thi khai bao `Roles`:

```powershell
@{ Name = 'herdr-backup'; Path = 'E:/Kztek_Firmwave/herdr-backup'; Roles = @('builder', 'debug') }
```

Pane dau tien tao tab moi, cac pane sau tach ra: pane thu hai tach doc (sang
phai), tu pane thu ba tach ngang (xuong duoi).

Kiem tra lanh/hong va luot `-Prune` deu bam theo `Roles` cua chinh project do,
nen project hai pane khong bi coi la thieu pane.

## Vi sao phai dong bang --worktree --all

`orca-layout.ps1` dong terminal bang `terminal close --worktree <path> --all`,
**khong** dong tung pane bang `--terminal`.

Dong tung pane de lai mot "resume record" cho moi pane co agent, nen moi lan dung
lai layout Orca cong them mot cap va duoi project hien **4 agent** trong khi chi
co 2 dang chay. Tai lieu cua `--all` ghi ro: *"durably removes its terminal tabs,
layouts, and resume records"*.

Da do: KzFlashTool 4 -> 2 ngay sau khi dong kieu nay, dung lai van giu 2. Ap cho
ca 5 project thi tat ca ve dung 2.

## Don ban ghi "sleeping agent session" thua

Moi lan dung lai layout, Orca ghi them mot cap ban ghi resume theo pane-key moi
va giu lai cap cu. Duoi moi project se hien **4 agent** trong khi chi co 2 dang
chay - hai cai kia tro ve **dung hai hoi thoai do**, chi la ban ghi resume thua.
Con so dung yen o 4, khong phinh them.

Muon ve dung 2:

```powershell
# tat han Orca truoc
.\clean-sleeping-sessions.ps1
# mo lai Orca
```

Script tu kiem tra Orca da tat chua, tu sao luu CSDL, va chi dong den worktree
cua cac project liet ke trong `orca-layout.ps1` (doc truc tiep tu file do).
Worktree khac - vi du `herdr-backup` - giu nguyen de van tu resume duoc.

`content_hash` trong bang la **sha256 hex cua payload**, script tinh lai sau khi
sua va tang `revision` len 1, nen Orca khong coi ban ghi la hong.

Tu khi `orca-layout.ps1` dong bang `--worktree --all`, van de nay **da duoc sua
tan goc** - khong con sinh ban ghi thua nua. Script duoi day chi con dung de don
tan du cu, hoac khi can kiem tra.

## Chi dan rieng cho pane reviewer

Pane `reviewer` duoc khoi dong kem `--append-system-prompt-file reviewer-prompt.md`,
nen no biet vai tro cua minh ngay tu dau: review doc lap, mac dinh chi doc va nhan
xet, va dung dung cong cu - agent `fw-reviewer` cho mot luot review day du, skill
`arm-cortex-expert` va `embedded-systems` khi can chieu sau ve chip.

Sua noi dung: `reviewer-prompt.md`. Khong can dung lai script.

Hai ly do khong lam cach khac:

- **Khong dat vao `CLAUDE.md` cua project**: builder dung chung thu muc nen se bi
  coi la reviewer luon.
- **Dung dang `-file`, khong dung `--append-system-prompt "<text>"`**: noi dung nam
  trong file nen lenh khoi dong van ngan. Orca go lai lenh do moi khi khoi dong lai
  va chuoi dai bi cat cut.

Builder khong nhan chi dan nay.


## Vong builder <-> reviewer tu dong

`review-relay.ps1` dang ky o `hooks.Stop` trong `~/.claude/settings.json`, chay sau
MOI luot cua MOI phien Claude, nhung chi lam viec voi pane ten `builder`/`reviewer`
cua Orca (tra bang `ORCA_PANE_KEY`). Herdr, herdr-backup, terminal thuong: thoat ngay.

- **Builder xong** va code DOI so voi lan gui truoc (HEAD + git status + git diff) ->
  gui reviewer `[auto-review] Vong n/3 ...`. Builder chi tra loi, khong sua -> im.
- **Reviewer xong** va dong cuoi la `KET LUAN: OK` / `KET LUAN: CON LOI` -> bao lai
  builder. Khong co dong do (tra loi cau hoi thuong) -> im.
- Toi da **3 vong tu dong** lien tiep; nguoi dung tu go vao builder thi dem lai.
- Noi dung dai ghi o `<project>/.git/orca-review/` (`builder-last.md`,
  `review-last.md`, `state.json`); tin nhan gui sang pane chi la mot dong tro toi file.
- Log: `%LOCALAPPDATA%\orca-review-relay.log`.

Tat: tao file `<project>/.git/orca-review/off` (mot project), hoac bo dong hook trong
settings.json (tat ca). Thu khong gui that: `$env:ORCA_REVIEW_RELAY_DRYRUN='1'`.

**Luu y:** tin nhan duoc GO vao pane doi dien - dang go do o pane do thi chu se tron.

## Dung tu may khac (remote)

May khac ghep cap bang `orca environment add --pairing-code ...` (da lam 09/10/2026,
qua Tailscale). Moi thu van chay tren laptop; may kia chi hien thi.

- **Bam project** tren may remote KHONG doi `activeWorktreeId` cua laptop. Watcher
  nhan ra qua `git check-ignore` trong `logs\main.trace.ndjson` (Orca chay lenh do o
  worktree dang duoc xem). Chi phan ung khi project dang xem DOI.
- **Nut Sleep** tren may remote khong gui gi sang laptop. Thay bang:
  dong tab (watcher thay `runtime.session-tabs.close` tu thiet bi remote -> ngu han
  bang `--all`), hoac go `ngu` trong pane debug.
- **Lech khung** khi ca hai may cung mo: PTY chi co mot kich thuoc, Claude fullscreen
  ve theo kich thuoc do. Doi kich thuoc cua so tren may dang dung de Orca cap nhat.

## Sidebar chia muc theo may (Local / kztek-build)

Orca KHONG co "Group by Host" (chi None/Status/PR/Project), nhung co san tieu de theo
may: hien khi `ui.visibleWorkspaceHostIds` la danh sach TUONG MINH >= 2 may. De `null`
("All hosts") thi project la chinh, may tron lan (`addHostSectionRows`,
`preferProjectGrouping`). Tren UI tich du moi may se tu quay ve `null`, nen laptop
(chi co 2 may) phai dat qua RPC - Orca dang chay van nhan, luu luon xuong DB:

```bash
python scripts/orca/orca-rpc.py ui.set '{"visibleWorkspaceHostIds":["local","runtime:148fb571-5896-4631-ba4c-6007203f662a"]}'
```

`runtime:<id environment>` lay tu `orca environment list --json`. Bo: tich "All hosts"
trong bo loc. May co >= 3 may (PC nha: local + laptop + kztek-build) lam duoc tren UI:
bo tich may khong can xem. Da dat cho laptop 04/11/2026.

### Nhom project (04/11/2026)

Moi runtime giu danh sach nhom RIENG: nhom tao tren laptop khong sang kztek-build.
`orca-groups.py` xep theo `PLAN` o dau file, chay lai bao nhieu lan cung duoc, chay o
ca hai may (server: `python3`, file phai bo CRLF). Them project moi -> them ten vao `PLAN`.

- Kztek_Firmwave = firmware MCU (STM32 co `.ioc`; KZ_FP_MODULE chua chot chip nhung cung la firmware).
- Linux_SoC = SDK_RV1126B, SDK_RV1103, SSC37X_CAM, BUILD_LUCKFOX3566. Tools = KzFlashTool, herdr-backup.
  Hardware = Cam bao trong, Bo nhan dien khuon mat (mach/tai lieu, chi laptop).
  Personal = ESP32-RS232 (project ca nhan, chi server, `~/personal/` ngoai thu muc cong ty).
- **Nhom 2 may PHAI cung ID.** Sidebar chi gop nhom trung ID (`getDistinctProjectGroups`,
  khong gop theo ten) -> laptop va server tu tao "Kztek_Firmwave" voi ID rieng = 2 tieu de.
  RPC khong cho dat ID, server cung khong nhan ID nhom la (`moveProject` doi thanh khong
  nhom). Da lam 04/11/2026: tat orca-server, doi ID trong `profile-state.db` (2 tai lieu
  `projectGroups`, `repos`; `content_hash` = sha256 payload, tang `revision`), bat lai.
  Sao luu o `~/.local/state/kz-orca/backup-20261104-141155/`. Tat server = dong moi
  terminal tren server -> hoi nguoi dung truoc.
- **Can Orca >= 1.4.230 o MAY CLIENT** (laptop, PC nha). Ban 1.4.225-1.4.229 khong loc nhom
  trung ID: moi project don vao tieu de dau, tieu de thu hai nam trong (loi #30045, do that
  04/11/2026 tren laptop 1.4.225). Server khong ve sidebar nen phien ban server khong anh huong.
- Them nhom MOI: tao o laptop truoc, roi lam lai buoc doi ID tren server. Chi them project
  vao nhom da co thi chay `orca-groups.py` o ca hai may la du. Nhom chi co project o MOT
  may (Hardware chi laptop, Personal chi server) thi tao thang o may do, KHONG can doi ID:
  may kia khong co project cua nhom nen `orca-groups.py` bo qua, khong sinh nhom thu hai.
- **Nhom con theo thu muc (Elevator)**: Orca >= 1.4.230 tu dung lai nhom con tu cau truc
  thu muc khi khoi dong (`createdFrom: folder-scan`, ID moi) va keo kz_e16/kz_e32 vao.
  Xoa la lan sau no lai dung -> giu, `orca-groups.py` bo qua project nam trong nhom con.
  Tren 1.4.225 nhom con ve de tieu de len dong khac; tu 1.4.248 ve dung (do 04/11/2026).

