# Migration of GEN3A boards to the new bootloader, firmware and LTE module firmware

| | |
|---|---|
| **Date** | 2026-10-09. Rewritten on 2026-10-13 for the design that was implemented that day: the firmware installs the bootloader itself, there is no installer image |
| **From** | Main board firmware `dev-new` (3.1.6.3, `b0b1c1d2`), bootloader `main` (`8019386`), LTE module with DCP firmware |
| **To** | Main board firmware `gen3b-dev` (3.2.0.0, `8cde4ae9` plus the uncommitted migration code; one binary for GEN3A and GEN3B), bootloader `new-bootloader` (3.2.0.0, `b5dbb4b`, one binary for both boards), LTE module with bridge firmware 4.2.0.0 (`lte-module-esp32`, branch `dev-dual-sim-uart-bridge`) |
| **Constraint** | Every unit is migrated over the network. No debugger, no site visit |
| **Basis** | The code of the four code bases, and runs on a GEN3A bench board on 2026-10-13 (5.2). The bench started from the old bootloader, not from `dev-new` itself, and its LTE module already had bridge firmware |
| **Status** | **Implemented in the firmware, not ready for the field.** What is left before the first unit is in Section 5 |

> **Confidential.** This document describes how the firmware of deployed units is replaced. Don't send it outside the team.

## Contents

1. [Summary](#1-summary)
2. [Start and target](#2-start-and-target)
3. [What stands in the way](#3-what-stands-in-the-way)
4. [Migration design](#4-migration-design)
5. [Work before the first unit](#5-work-before-the-first-unit)
6. [Migration guide](#6-migration-guide)
7. [Failures and recovery](#7-failures-and-recovery)
8. [Rollout](#8-rollout)
9. [Open questions](#9-open-questions)
- [Appendix A: Flash maps](#appendix-a-flash-maps)
- [Appendix B: Found on the way](#appendix-b-found-on-the-way)

## 1. Summary

- **The target firmware migrates the unit itself.** The old bootloader installs it as a normal update: both firmwares are linked at `0x08040000`. On its first boot the firmware takes over the settings, writes the new bootloader and a copy of itself into the second flash bank, checks them, and switches the banks with one option bit. There is no installer image.
- **The bootloader is never erased while it is the only one.** Until the option bit is set, the old bootloader and the running firmware are untouched, and every step can be repeated. On the bench the sequence survived resets at six points of it.
- **Each unit makes one hop without a network.** The old firmware can't use an LTE module with bridge firmware, and the new one can't use a module with DCP firmware. So the main board and the module change in one sequence that runs from files on the SD card.
- **A unit that fails before the bank swap comes back on `dev-new` by itself.** After three failed attempts the firmware asks the old bootloader to install the staged `dev-new` image again. After the swap there is no automatic way back: a guard gives the LTE module's update steps new attempts, and the state stays in `MIGRATE.TXT`.
- **Lock PINs are not migrated.** The server sends them again after the unit is back online.
- **Not yet shown on hardware:** the start from a real `dev-new` 3.1.6.3, the LTE module's change from DCP to bridge firmware as part of this sequence, and a power cut during the option byte write (Section 5).

## 2. Start and target

| | Old | New |
|---|---|---|
| Bootloader | `main`: at `0x08000000`, reads `UPDATE.TXT`, erases `0x08040000` to `0x083FDFFF` and writes the file there. No check of the image, no second copy, no watchdog | `new-bootloader` 3.2.0.0: two bank layout with a bank swap, journal of boot flags, rollback to the other bank, optional AES decryption, watchdog of 65 s |
| Pins the bootloader uses | SD power on PA7 | Chosen at boot, by the I2C bus on which the RTC answers (since `b5dbb4b`). GEN3B: SD power on PB8, card detect on PD4, LEDs on PB9 and PE0. GEN3A: SD power on PA7, card detect on PF13, LEDs on PG4 and PG5 |
| Main board firmware | `dev-new` 3.1.6.3, linked at `0x08040000`, up to 3832 KB | 3.2.0.0, linked at `0x08040000`, up to 1200 KB. One binary for both boards: it finds its board at boot (review rev. 16) |
| Settings page | `0x083FE000` (last page of bank 2) | `0x08032000` and its copy at `0x08034000`, `dev-new` layout (review M12, H1). Moved there on 2026-10-14 (`680db9a8`) and merged into `gen3b-dev-add-migration` the same day (merge not yet committed); `9209b291` alone still has `0x08024000` |
| Boot flags | none | `0x08020000`, shared with the bootloader |
| Lock PINs and lock texts | External OCTOSPI flash | `LOCK_INFO.BIN` on the SD card. The OCTOSPI flash isn't used |
| Network | LTE module with DCP firmware: the module's ESP32 runs MQTT and HTTP | LTE module with bridge firmware: the ESP32 passes the modem's UART through, the main board runs CMUX, PPP, TLS and MQTT |
| LTE module firmware | DCP: 3.0.2.3 on the single SIM PCB (ESP32), 3.1.2.3 or 3.1.3.4 on the dual SIM PCB (ESP32-S3) | Bridge 4.2.0.0: `LTEESP32.BIN` (single SIM), `LTEESPS3.BIN` (dual SIM) |
| Main board update | File from a URL to the SD root, `UPDATE.TXT`, reboot | The same fields in `UPDATE.TXT`, plus `isEncrypted`. The image goes to the inactive bank |

`UPDATE.TXT` has the same fields for both bootloaders: `updateFirmware`, `isUpdated`, `newFirmwareFileName`. `dev-new` also reads `firmwareVersion`, without a check that it is there, so the firmware writes it on the way back (4.5).

## 3. What stands in the way

Each point comes from the code. The last column says how the design deals with it.

| # | Problem | Evidence | Handled by |
|---|---|---|---|
| P1 | **No bootloader can replace itself.** Both only write the application area | Old: `DFU_startFirmwareUpdate()` erases from `0x08040000`. New: `startFirmwareUpdate()` erases the inactive application | The firmware writes the new bootloader into the other bank and swaps (4.2) |
| P2 | **The new bootloader was a GEN3B build** when this plan was first written | `main.h` of `new-bootloader` at `ef76852` | Solved: since `b5dbb4b` the bootloader finds its board at boot. On a GEN3A bench board it started the firmware and ran an update from the SD card (5.1) |
| P3 | **The settings page moved.** The new firmware reads `0x08032000` (`0x08024000` on `9209b291`); an empty page there got defaults "with a new ID" | `internal_flash_driver.c`: `SETTINGS_FLASH_ADDRESS`, `IFD_init()` | The firmware takes the old page over (4.2). Run on the bench with `9209b291`, not yet with the merged build |
| P4 | **The lock PINs are in the external flash.** The new firmware reads `LOCK_INFO.BIN` from the SD card and doesn't drive the OCTOSPI flash | `dev-new` `lock_controller.c`: `EFD_writePins()`; new `sd_content_manager.c`: `LOCK_INFO_FILE_NAME` | Decided: the server sends the PINs again (6.6) |
| P5 | **The unit is offline between the two changes.** A module with DCP firmware is no network device for the new firmware, and the board reboots every 300 s | Review M9 and M21 | Everything is on the SD card before the trigger (4.3) |
| P6 | **`dev-new` runs update scenarios too.** 50 s after every boot it reads `Updates/update_scenario.json`, and it knows the device name `LTE module`. It would give its own module the bridge firmware and go offline for good | `dev-new` `devices_firmware_updater.c`: `DFU_task()`; default `DAILY_REBOOT_IS_ENABLED` 1 | The scenario is staged under another name. The firmware puts it in place only when it runs under the new bootloader (4.2) |
| P7 | **`dev-new` can only download a file to the SD root** | `dev-new` `sdcard_manager.c`: `initFileDownloadGeneric()` | Files are staged in the root; the firmware moves them into `Updates/` (4.2) |
| P8 | **The old flash layout crosses both banks, the new one needs them as two copies** | `dev-new` linker script: `FLASH` 3832K | The firmware erases the part of bank 2 it writes |
| P9 | **The old bootloader doesn't check what it writes** and drops the last bytes of a file whose size isn't a multiple of 16 | Old `SDM_witeFileToFirmwareSlot()`, `DFU_writeFirmwarePart()` | `dev-new` checks the download (length and CRC). The linker script pads the image to 16 bytes (`.image_padding`) |
| P10 | **After the bank swap the other bank holds the old bootloader** | New `swapToInactiveBank()`: `BS_mirrorOtherRegions()`, then `BS_toggle()` | No problem in this design: the other bank also holds the same firmware, and an update or a rollback first copies the new bootloader over the old one. An update was run on the bench (5.1) |
| P11 | **Nothing in the new firmware gives up on a module that never becomes a network device.** A scenario step is dropped after three failed attempts, and the board then reboots every 300 s for good | `devices_firmware_updater.c`, `network_interface_manager_fsm.c` | The guard gives the LTE module's steps new attempts for 20 boots (4.5). After that the unit needs help |

## 4. Migration design

### 4.1 The pieces

| Piece | What it is | State |
|---|---|---|
| Target firmware | `MB_3.2.0.0.BIN`, the same binary as for GEN3B. It holds the migration code (`migration_manager.c`) | Implemented, bench tested (5.2) |
| New bootloader | `new-bootloader` from `b5dbb4b`, Release build, the same binary as for GEN3B, 78 KB | Exists. Staged as a file, e.g. `BL_3.2.0.0.BIN` |
| Bridge images | `LTEESP32.BIN`, `LTEESPS3.BIN` | Exist, bench tested on their own (review rev. 13 to 15) |
| Update scenario | The steps `LTE module` and `LTE DS module` of the new firmware (see `UPDATE_SCENARIO.md`, 7.4), staged as `SCENARIO.NEW` | Exists. Not yet run to its end as part of a migration |
| Manifest | `MIGRATE.TXT`: what to install, and the state of the migration | Implemented |
| Rollback image | The `dev-new` image the unit runs, for the way back before the swap | Server side |

### 4.2 What the firmware does

Without `MIGRATE.TXT` on the SD card none of this happens, except the takeover of the settings.

**At every start, before anything else uses the settings** (`IFD_init()`):

- When neither settings page at `0x08032000`/`0x08034000` holds a valid config (on `9209b291`: when the page at `0x08024000` is empty or has a wrong CRC), the banks are not swapped, and the page at `0x083FE000` is valid: that page is taken over. This comes before the identity record of a new page is used. The after-update device check doesn't run against what `dev-new` saved: since review rev. 22 it starts on the bootloader's `bootAfterUpdate` flag, which the old bootloader doesn't write, and the new bootloader's flags page starts blank after the migration. The defaults of the fields `dev-new` doesn't know are set as after an update, and all of it goes into one write of the two pages.
- So the takeover is repeated when a power cut leaves the new pages half written. A page is programmed from its end, so a cut in the first write leaves a page with a valid identity record and no valid config, with the same identity fields as the old page. A valid identity record with other identity fields (the unit got a new ID since the takeover) wins: then the old page is not taken over. The old page stays as it is until the migration is done; state `done` erases it under the flash lock.

**The migration manager** runs in the DFU thread right after boot, before the update scenario is looked at.

State `staged` or `writing`, under the old bootloader:

1. Save state `writing`.
2. **Check.** The bootloader file: present, at most 128 KB, size and CRC-32 as in the manifest. The rollback image is present. Bank 2 is not write protected.
3. **Erase** the part of bank 2 the new layout uses: `0x08200000`–`0x0823FFFF` and `0x08240000`–`0x0836BFFF`. The old settings page at `0x083FE000` is outside.
4. **Write.** The bootloader file to `0x08200000`. The firmware, as it is in bank 1, to `0x08240000`. The flags page at `0x08220000` stays blank.
5. **Read back.** The bootloader against the file, the firmware against bank 1, and the vector table.
6. Save state `installed`.
7. **Settings.** Copy `0x08022000`–`0x0803FFFF` to bank 2 and compare, repeated up to three times. Settings writes are held back from the copy until the swap (`IFD_beginUpdate()`), so the other bank gets the last record and no write lands in between.
8. **Set the bank swap option bit.** The MCU resets and starts from bank 2: new bootloader, then the same firmware.

A step that fails is counted in `attempts`, with its reason, and the board reboots to try again. After 3 failures: 4.5. A reset or a power cut is not counted.

Under the new bootloader (the banks are swapped, or the flash at `0x08000000` equals the bootloader file), in any state but `done` and `failed`:

9. Move the files named in `moveToUpdates` from the SD root to `Updates/`, and the scenario file to `Updates/update_scenario.json`. This is done only here, so `dev-new` can never find the scenario (P6).
10. Count the boot in `bootsAfterInstall`. Give the scenario steps for an LTE module their attempts back (4.5).
11. At the first MQTT connection: state `done`, and the old settings page is erased, so that nothing takes it over later.

Why it is safe against a power cut:

| Power is cut | State | Next boot |
|---|---|---|
| While the old bootloader writes the target firmware | `UPDATE.TXT` still has `isUpdated` 0 | The old bootloader writes it again |
| While the firmware stores settings in its first seconds | The old page is untouched | The takeover runs again. Run on the bench |
| During steps 1 to 7 | Bank 1 is untouched | The steps run again from the start. Run on the bench |
| During step 8 | One option byte write. Expected: the old value stays, or the defaults are loaded, and the default is "not swapped". **Confirm this in the reference manual and by test before this row counts as safe** | Expected: old bootloader, the steps again |
| After step 8 | Bank 2 is complete and checked | New bootloader |

Writing the bootloader in place from the application was rejected: it has a window of one to two seconds in which a power cut leaves no bootloader.

### 4.3 The files and where they go

`dev-new` downloads every file to the SD root (P7).

| File in the SD root | Purpose | Used by |
|---|---|---|
| `BL_3.2.0.0.BIN` (any name) | New bootloader, named in the manifest | Firmware, step 4 |
| `LTEESP32.BIN`, `LTEESPS3.BIN` | Bridge images. Moved to `Updates/` in step 9 | Scenario |
| `SCENARIO.NEW` (any name but the real one) | The scenario. Becomes `Updates/update_scenario.json` in step 9 | Scenario |
| `LTE_CONFIG.json` | Optional: the LTE settings, for a SIM that needs its own APN (Q2) | Firmware |
| `3.1.6.3.bin` | The `dev-new` image the unit runs, for the way back | Old bootloader |
| `MIGRATE.TXT` | The manifest, staged last | Firmware |
| `MB_3.2.0.0.BIN` | The target firmware. Arrives with the update command, not with the staging | Old bootloader |

`MIGRATE.TXT`:

```json
{
    "state": "staged",
    "bootloader": { "file": "BL_3.2.0.0.BIN", "size": 78008, "crc32": 1505638832 },
    "rollback": { "file": "3.1.6.3.bin", "version": "3.1.6.3" },
    "scenario": "SCENARIO.NEW",
    "moveToUpdates": ["LTEESP32.BIN", "LTEESPS3.BIN"]
}
```

- `crc32` is the standard CRC-32 (as zlib computes it) of the bootloader file, as a number. The values above are those of the Release build of `b5dbb4b` used on the bench.
- At most 4 files in `moveToUpdates`.
- The firmware adds `reason`, `attempts` and `bootsAfterInstall`, and rewrites the file when the state changes.
- States: `staged`, `writing`, `installed`, `done`, `failed`.

The scenario gives the LTE module the bridge firmware. Write it per unit from the module's hardware version in the devices list, with the right image first:

```json
{
    "scenarioVersion": "MIG-1",
    "updateSteps": [
        { "updateDeviceName": "LTE module", "fileName": "LTEESPS3.BIN", "minimumRequiredVersion": "0.0.0.0", "updateStatus": 0, "allowSkip": true },
        { "updateDeviceName": "LTE module", "fileName": "LTEESP32.BIN", "minimumRequiredVersion": "0.0.0.0", "updateStatus": 0, "allowSkip": true },
        { "updateDeviceName": "LTE DS module", "fileName": "LTEESPS3.BIN", "minimumRequiredVersion": "0.0.0.0", "updateStatus": 0, "allowSkip": true }
    ]
}
```

This is example 7.4 of `UPDATE_SCENARIO.md`: the name `LTE module` doesn't tell which chip the module has, so there is one step per image. A module refuses the image of the other chip, and each refusal costs a reboot and about two minutes.

### 4.4 The sequence

```mermaid
sequenceDiagram
    participant S as Server
    participant D as dev-new firmware
    participant OB as Old bootloader
    participant F as Target firmware
    participant NB as New bootloader
    participant M as LTE module

    Note over S,M: Online, on dev-new
    S->>D: Pre-flight queries
    S->>D: Download the staged files to the SD root
    S->>D: Folder listing, check names and sizes
    S->>D: Mainboard update with length and CRC (target firmware)
    D->>D: Download, check, write UPDATE.TXT, reboot

    Note over S,M: Offline from here
    OB->>OB: Write the target firmware to 0x08040000
    OB->>F: Jump
    F->>F: Take the settings over from 0x083FE000
    F->>F: Check files, write bank 2, read back
    F->>NB: Set the bank swap bit, reset
    NB->>F: Jump
    F->>F: Move the files, put the scenario in place
    F->>M: Scenario at 50 s: bridge image over DCP
    M->>M: Check image, restart as bridge
    Note over M: Point of no return
    F->>F: Reboot

    Note over S,M: Online again, on the new stack
    F->>M: Modem found behind the bridge, PPP, MQTT
    F->>S: Connect message, devices list
    S->>F: Checks, lock PINs
```

### 4.5 The ways back

**Before the bank swap.** After 3 failed attempts the firmware saves state `failed` with the reason, writes `UPDATE.TXT` for the rollback image and reboots. The old bootloader installs `dev-new` again. The old settings page is untouched, and no scenario was put in place. Run on the bench with a wrong CRC in the manifest. Without the rollback image the firmware could not go back, so step 2 refuses to start without it.

**After the bank swap there is no automatic way back.** The guard does two things:

- At each of the first 20 boots after the swap it gives the scenario steps whose device name starts with `LTE` their attempts back. A module with DCP firmware doesn't always answer (review M21 and M24).
- It counts the boots in `bootsAfterInstall` and sets state `done` at the first MQTT connection.

A unit that isn't online after those boots stays on the new firmware and reboots every 300 s. It needs a visit.

**After the module has taken the bridge firmware** there is no way back in any design: `dev-new` can't use the module.

A later rollback by the new bootloader (the firmware marked itself invalid) has a sound place to go: the other bank holds the same firmware, and the bootloader copies itself and the settings there before it swaps. Not run on the bench.

## 5. Work before the first unit

### 5.1 The new bootloader on GEN3A

- **In the source since `b5dbb4b` (2026-10-12).** At its start the bootloader probes the RTC on I2C4 and on I2C6, which is how the firmware finds its board too. On GEN3A it then uses the SD power on PA7, the card detect on PF13 and the LEDs on PG4 and PG5.
- **Before the board is known, and when the RTC answers on neither bus, it drives the SD power and LED pins of both boards.** From the two pin lists of the firmware (`main.h`, `board_gen3a_pins.h`):
  - on a GEN3A board the GEN3B pins it drives (PB8, PB9, PE0) have no other role, and PD4, which is `GEN3A_DS_Reset`, is only read;
  - on a GEN3B board it drives PA7 high, which has no role there, and PG4 and PG5, the LED pins of GEN3A. PG4 is the power enable of module slot 3 on GEN3B, and PG5 is the input `MD3`. Both are held low until the board is known. If it stays unknown they follow the LEDs, so slot 3 is powered while the green LED is on. Check on the schematic that driving `MD3` does no harm.
- **Run on a GEN3A bench board on 2026-10-13:**
  - it starts the firmware after the bank swap of a migration, and after resets;
  - an update from the SD card (`UPDATE.TXT`, the firmware image in the root): the image was written to the other bank, the bootloader copied itself over the old bootloader there, the banks were swapped back, a flags record was written and `UPDATE.TXT` was marked. So the card detect on PF13 works.
- **Not run:** a rollback after the firmware marks itself invalid.
- Decide on the AES key before the first release. The key in `CMakeLists.txt` of `new-bootloader` is in the repository; every unit that gets this bootloader keeps its key until the bootloader is replaced again.

### 5.2 The migration code in the firmware

Implemented on 2026-10-13: `migration_manager.c`, `bank_swap.c`, `data_structs/migration_manifest.c`, the takeover of the settings in `internal_flash_driver.c`, and helpers in `sd_content_manager.c` and `sdcard_manager.c`.

Run on the GEN3A bench board that day, with the debugger and without test code in the firmware. The files were put on the SD card with the firmware's own SD functions.

| Run | Result |
|---|---|
| Takeover of the settings: old bootloader, new page blank, old page present | The unit's ID, port functions and hardware version. No device check started |
| Wrong CRC of the bootloader in the manifest | 3 attempts, state `failed` with the reason, `UPDATE.TXT` written. The old bootloader installed the rollback image |
| Whole chain from the old bootloader: `UPDATE.TXT` for the target firmware, reset | The old bootloader installed the image (1.08 MB, a multiple of 16 bytes). Settings taken over. Bank 2 written and checked in 9.4 s. Swap. Boot through the new bootloader. File moved, scenario put in place and its step tried. MQTT at 39 s. State `done` |
| Six resets in a row: three about 3 s after the start, when the firmware stores settings, and three while it wrote bank 2 (5.5 s, 8 s and 10.3 s after the start) | Each next boot started again, with the takeover of the settings repeated. The run ended with the swap, the unit's settings, the guard's two log lines, and state `done` |
| Flash after that run | The bootloader in the active bank equals the staged file, both banks hold the same firmware, the old settings page is blank after `done` |
| Short stress run on the migrated board (reboots, a lost LTE link, MQTT commands, SD writes) | No fault |

In a first run a reset in the first seconds ended in default settings, with only the identity kept: the half written page had a wrong CRC. The takeover is now repeated in that case, and the table shows the runs after that change.

**Not run, and needed before the first unit:**

- The start from `dev-new` 3.1.6.3 itself: its download, its `UPDATE.TXT`, its settings page. The bench started from the old bootloader with an `UPDATE.TXT` written by the debugger, and the rollback image was a build of this branch from 2026-10-08, not `dev-new`.
- The LTE module's change from DCP to bridge firmware inside this sequence. The module on the bench already had bridge firmware; the scenario step was run against a module type that isn't fitted, to see the guard work.
- A real power cut, above all during the option byte write. The bench used resets.
- The guard's limit of 20 boots, a missing bootloader file, a write protected bank.
- The image built in Release (Q7).
- A GEN3B board with this build. Without `MIGRATE.TXT` the new code does nothing there but look for an old settings page when its own is empty or damaged, and with swapped banks not even that.
- The runs above with the merged build (`9209b291` plus the settings move `680db9a8`, 2026-10-14): the takeover now writes the two pages at `0x08032000`/`0x08034000`, and a reset during its first write must lead to the takeover again, not to the identity record.

### 5.3 Other work in the firmware

- Decide Q2, the LTE settings.
- Run the single SIM module with DCP firmware 3.0.2.3 through the `LTE module` scenario step. It was only updated by a direct call so far.
- **Board detection.** The firmware finds its board by the RTC or the humidity sensor, and takes the stored board when neither answers. A migrated unit has no stored board at its first start. A unit whose two I2C devices both fail to answer then waits with its pins unconfigured: for good under the old bootloader, which starts no watchdog. Only resets were tested on the bench, not a start after power-up.
- **Settings store (review H1).** Since `680db9a8` the settings are kept in two pages written one after the other, and a plain boot stores nothing. On the bench a cut write always left the old or the new config and the ID (review H1, rev. 19). Until the migration is done the old page also covers a unit whose two pages are both damaged. Since review rev. 22 a reboot writes no settings page: the reboot reason is kept in a backup register, the bank swap of the migration should show as "Bank swap" (an option-byte reload was run on the bench, the migration's swap not). Since review rev. 21 a flash ECC double error in a settings page (a quadword cut while it was programmed) is cleared in the NMI handler and the page counts as damaged, where it used to hang the unit at every start; all flash writers share one lock. Still open in H1: setters take no lock, the boot flags journal is written from the hard fault handler.

### 5.4 Server

- Host the files under a path that contains `Updates/`: `dev-new` takes the file name of a main board update from the part after it.
- A job per unit that runs Section 6 and records each answer.
- The CRC of `fileCrc` in the form the server already uses for `/devices/firmwareUpdateWithValidation`, and the CRC-32 of the bootloader file for the manifest.
- Send the lock PINs again when a migrated unit connects.

### 5.5 Dress rehearsal

Four complete migrations on bench units, each from a freshly installed `dev-new`, driven only by the server job: one with a single SIM module, one with a dual SIM module, one that is made to fail before the bank swap, and one whose module is made to refuse the bridge image. No debugger attached.

## 6. Migration guide

Topics are relative to the unit's ID, e.g. `<id>/sd/getFolderContent`. Commands and fields are those of `dev-new` 3.1.6.3.

### 6.1 Which units qualify

| Check | Required | How |
|---|---|---|
| Board | GEN3A, hardware 3.0.0.x | Devices list |
| Firmware | `dev-new` 3.1.6.3. Bring older units to it first, with a normal update | Devices list |
| Network device | An LTE module with DCP firmware: `LTE module` or `LTE DS module`. Leave out units with any other network device (Q3) | Devices list |
| Module hardware | Known, to order the scenario steps: 3.0.0.3 is the single SIM PCB, 3.0.2.0 the dual SIM PCB | Devices list |
| SD card | Present, writable, 10 MB free | `/sd/getFolderContent` with `{"folderPath": "/"}` |
| Power | Grid power, or a battery that lasts an hour | Power status |
| Lockers | The PINs are sent again afterwards (6.6). Until that is in place: no parcel in the unit | Server |
| Signal | Good enough for a 1 MB download without a break | Network quality report |
| Time | Not within an hour of the daily reboot (01:00 by default) | Daily reboot settings |

### 6.2 Stage the files

1. Send one download per file, and wait for its status before the next:

   Topic `/sd/downloadFileWithAuth`
   ```json
   { "url": "https://<host>/Updates/gen3a/BL_3.2.0.0.BIN", "login": "<login>", "password": "<password>", "filePath": "/BL_3.2.0.0.BIN" }
   ```
   - `filePath` starts with `/` and has no folder (P7).
   - The result comes on `/sd/downloadFileStatus`.
2. Download in this order: the bootloader file, `LTEESP32.BIN`, `LTEESPS3.BIN`, `LTE_CONFIG.json` if the SIM needs it, the unit's `dev-new` image if it isn't on the card, `SCENARIO.NEW`, and `MIGRATE.TXT` last.
3. **Never download a file named `update_scenario.json`,** and don't create `Updates/update_scenario.json` by any other way (P6).

### 6.3 Check the card

1. Topic `/sd/getFolderContent`, payload `{"folderPath": "/"}`. The answer comes on `/sd/onFolderContentReceive`.
2. Compare every staged file's name and size with what was sent. A file with the wrong size: delete it with `/sd/deleteFile` and `{"filePath": "/<name>"}`, and download it again.
3. Check that `MIGRATE.TXT` and the rollback image it names are there. **Don't trigger without them:** without the manifest the target firmware does nothing and the unit stays offline on it, and without the rollback image there is no way back.
4. Check that `Updates/` holds no `update_scenario.json`.

The sizes are all the server can check here. The firmware checks size and CRC-32 of the bootloader file before it changes anything. The LTE module checks its own image.

### 6.4 Trigger

Topic `/devices/firmwareUpdateWithValidation`
```json
{ "deviceName": "Mainboard", "fileURL": "https://<host>/Updates/gen3a/MB_3.2.0.0.BIN", "fileLength": <bytes>, "fileCrc": <crc> }
```

- The URL must contain `Updates/`. The part after the last `/` becomes the file name on the card.
- `dev-new` downloads the file, checks length and CRC, writes `UPDATE.TXT` and reboots. From that reboot on the unit is offline.
- Don't send anything else to the unit after this command.

### 6.5 Wait

| Step | What happens in the unit | Time |
|---|---|---|
| 1 | `dev-new` downloads and checks the image, reboots | Estimate: 1 to 2 min |
| 2 | The old bootloader writes the target firmware | Not timed on the bench |
| 3 | The firmware takes the settings over, writes and checks bank 2, swaps the banks | Bench: 10 s |
| 4 | New bootloader, the firmware starts, the scenario starts at 50 s | Bench: 50 s |
| 5 | The LTE module takes its bridge image, the board reboots | Estimate from `UPDATE_SCENARIO.md`: 1 to 2 min |
| 6 | Modem found, MQTT connects | Bench, with a module that is a bridge already: 39 s after the boot |
| | Only if the first scenario step had the image of the other chip: three refused attempts, then the next step | Up to 15 min more |

**Expect the unit on the new stack within 30 minutes.** A unit that failed before the swap comes back on `dev-new` within some minutes of the trigger. A unit that has shown neither after two hours has failed. See Section 7.

### 6.6 Check and finish

When the unit connects again:

| Check | Expected |
|---|---|
| It connects at all, with its old ID | The settings came over (P3) |
| Devices list: main board | Firmware 3.2.0.0, and the hardware version the unit had (it comes from the settings) |
| Devices list: network device | `LTE ESP modem` or `LTE ESP DS modem`, version `<bridge version> \| <modem firmware>` |
| Serial number, server address, activation state | As before |
| `MIGRATE.TXT` (upload it) | State `done`, `bootsAfterInstall` small |
| Log of the day (upload it) | `MIG Migration is done`, no `HARD FAULT`, no reboot loop |

Then:

- Send the lock PINs again (P4).
- Delete the staged files from the SD root, and `MIGRATE.TXT`.

No closing update is needed: the other bank holds the same firmware. The first normal update puts the new bootloader into that bank too.

## 7. Failures and recovery

| What is seen | Likely cause | What the unit did | What to do |
|---|---|---|---|
| A download fails during staging | Network | Nothing has changed | Repeat the download |
| The unit stays on `dev-new` after the trigger, with an update error | Length or CRC of the firmware image didn't match | `dev-new` reboots with "update failed" | Check the hosted file, trigger again |
| The unit is back on `dev-new` within some minutes | The firmware could not install the bootloader: manifest, file CRC, flash write, write protection | Three attempts, then the way back of 4.5 | Upload `MIGRATE.TXT`: it holds the reason. Fix the cause, delete `MIGRATE.TXT`, stage it again with state `staged`, trigger again |
| The unit doesn't come back | See below | | Site visit |

A unit that doesn't come back has one of these states. None can be told apart from the server:

- The firmware runs under the old bootloader and can't go on or back: no `MIGRATE.TXT`, or the old bootloader could not install the rollback image.
- The banks are swapped and the module still has DCP firmware: it took no bridge image in 20 boots.
- The module has bridge firmware and the modem doesn't connect: SIM, APN, signal. The LTE settings of `dev-new` live in the module, the new firmware reads `LTE_CONFIG.json` from the SD card (Q2).
- The SD card failed during the hop.
- The firmware doesn't find its board: the RTC and the humidity sensor don't answer (5.3).
- A defect that the tests didn't find.

For the visit: a card with a prepared `Updates/` folder, as in `UPDATE_SCENARIO.md`, recovers a unit whose main board runs the new stack. A unit without a working bootloader needs the debugger.

## 8. Rollout

| Stage | Units | Go on when |
|---|---|---|
| Bench | The four runs of 5.5 | All four end as planned, twice in a row |
| Pilot | 3 to 5 units that are easy to reach, at least one of each module type | A week without a reboot loop, a lost setting or a lock fault |
| First batch | 20 units, one at a time | No unit lost. Every failure went back to `dev-new` by itself and is explained |
| Fleet | Batches of a size that the service team could visit in a day if all failed | Failure rate of the batch before stays under the agreed limit |

- Migrate one unit at a time until the first batch is through. After that the staging can run on many units at once; the trigger stays one unit at a time per site.
- Keep a list per unit: module type, times of 6.5, result.
- Stop the rollout at the first unit that doesn't come back, until its state is known.

## 9. Open questions

| # | Question | Why it matters | Who |
|---|---|---|---|
| Q1 | Decided on 2026-10-13: the server sends the lock PINs and lock texts again after the migration | A unit with parcels in it doesn't open for its PINs until then | Backend |
| Q2 | Where do the APN and the other LTE settings come from after the migration? In `dev-new` the module holds them. The new firmware reads `LTE_CONFIG.json` from the SD card and uses the APN `internet` without it; the function that would save settings sent by the server (`SCM_writeLteSettings()`) isn't called anywhere | A unit with a SIM that needs its own APN would stay offline. `LTE_CONFIG.json` may have to be one of the staged files | Firmware |
| Q3 | Are there GEN3A units whose network device is not an LTE module: NB-IoT module, LAN, Wi-Fi? | This plan covers LTE modules only | Fleet data |
| Q4 | Which `dev-new` versions are in the field, and do all have `/devices/firmwareUpdateWithValidation` and `/sd/downloadFileWithAuth`? | Older units need an update to 3.1.6.3 first | Fleet data |
| Q5 | Are the option bytes of field units as on the bench: no write protection, read-out protection level, bank swap off? | The firmware stops at a write protected bank 2 and goes back to `dev-new` | Production records, one read on a returned unit |
| Q6 | Encrypted or plain images for the new bootloader, and which key? | The key is fixed at the migration | Firmware and security |
| Q7 | Does the old bootloader install the target firmware built in Release, and does the migration run from it? | The bench used the Debug build | Bench |
| Q8 | Can `dev-new` delete or replace `MIGRATE.TXT`, for a second attempt on a unit that went back? | The second attempt needs the state `staged` again | Bench |

## Appendix A: Flash maps

The MCU has 4 MB of flash in two banks of 2 MB, with pages of 8 KB.

**Old**

| Address | Size | Content |
|---|---|---|
| `0x08000000` | 256 KB reserved | Bootloader `main` |
| `0x08040000` | up to 3832 KB, across both banks | `dev-new` firmware (about 1 MB used) |
| `0x083FE000` | 8 KB | Settings |

**New, the same in each bank**

| Offset in the bank | Size | Content |
|---|---|---|
| `0x000000` | 128 KB | Bootloader |
| `0x020000` | 8 KB | Boot flags journal. Not copied to the other bank |
| `0x024000` | 16 KB | `CRYPTO`, unused (see F2) |
| `0x032000` | 16 KB | Settings of the firmware, primary page and copy (`EEPROM` in the firmware's linker script, `SETTINGS` in the bootloader's) |
| `0x040000` | 1200 KB | Firmware |

The active bank appears at `0x08000000`, the other one at `0x08200000`. An update writes the firmware to the other bank, copies the first 256 KB there except the flags page, and swaps.

**During the migration, before the swap**

| Address | Content |
|---|---|
| `0x08000000` | Old bootloader |
| `0x08032000` | Settings, taken over from `0x083FE000`, and their copy at `0x08034000` |
| `0x08040000` | Target firmware, installed by the old bootloader |
| `0x08200000` | New bootloader, written by the firmware |
| `0x08220000` | Blank flags page |
| `0x08232000` | Copy of the settings pages |
| `0x08240000` | Copy of the target firmware |
| `0x083FE000` | Old settings page, left as it is until the migration is done |

After the swap the lower and the upper half change places. The old settings page then appears at `0x081FE000`; it is erased when the state becomes `done`.

## Appendix B: Found on the way

| # | Where | Finding |
|---|---|---|
| F1 | Firmware, `boot_manager.c`, `writeBootloaderFlags()` | When the flags page was full it was erased with `FLASH_BANK_1`, whatever the bank swap bit said. **Changed on 2026-10-13:** the bank follows the swap bit, as in the settings driver. Not run on the bench: a page holds 512 records |
| F2 | Firmware and bootloader linker scripts | The firmware keeps its settings at `0x08024000`. Both linker scripts name that region `CRYPTO` and have a `SETTINGS` (bootloader) or `EEPROM` (firmware) region at `0x08032000`. Nothing is placed in either region, so it works, but one of the two is wrong. **Changed on 2026-10-14 on `gen3b-dev-ifd-fault-safety` (`680db9a8`, not yet in `gen3b-dev`):** the settings moved to `0x08032000`. Nothing is taken over from `0x08024000`: only the bench boards ran a build that used it (GEN3A, and GEN3B as found later on 2026-10-14; both had their record copied with the debugger). Merged into `gen3b-dev-add-migration` on 2026-10-14 (not yet committed) |
| F3 | Bootloader `new-bootloader`, `CMakeLists.txt` | A default AES key and IV are in the repository, used when the build gives none |
| F4 | Bootloader `new-bootloader` | A plain image is written without any check of its content; commit `2163e4f` took the CRC check out. Only the vector table is looked at afterwards. A damaged file that starts well is installed |
| F5 | `dev-new`, `initFileDownloadGeneric()` | The file is created by its bare name and opened by its full path, so a download into a folder fails (P7) |
| F6 | `dev-new`, old bootloader | The condition for the last part of a file is `(size / 8192) % 8192`, and the part is written in units of 16 bytes: the last `size % 16` bytes of an image are not written (P9). **Handled on 2026-10-13:** the linker script pads the firmware image to a multiple of 16 bytes |
| F7 | Firmware, `IFD_init()` | An empty settings page was filled with defaults and a new ID without a look at the old address. **Changed on 2026-10-13:** the old page is taken over (4.2) |
