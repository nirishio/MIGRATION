"""Assembles the GEN3A migration package described in MIGRATION_GUIDE_GEN3A.md (4.3, Section 6).

Usage:
  python make_package.py --out <folder> --bootloader <bin> --firmware <bin>
                         --bridge-esp32 <bin> --bridge-esp32s3 <bin>
                         [--rollback-version 3.1.6.3] [--rollback-image <bin>]
                         [--firmware-version 3.2.0.0] [--note "<text>"]
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import zlib

BOOTLOADER_MAX_SIZE = 128 * 1024          # BS_BOOTLOADER_SIZE
FIRMWARE_MAX_SIZE = 1200 * 1024           # BS_APP_MAX_SIZE
FIRMWARE_ADDRESS = 0x08040000
FLASH_END = 0x08400000
RAM_START = 0x20000000
RAM_END = 0x20270000
ESP_IMAGE_MAGIC = 0xE9
ESP_CHIP_IDS = {'esp32': 0x0000, 'esp32s3': 0x0009}
MAX_MOVED_FILES = 4                       # DS_MM_MAX_MOVED_FILES

BRIDGE_FILES = {'esp32': 'LTEESP32.BIN', 'esp32s3': 'LTEESPS3.BIN'}
SCENARIO_FILE = 'SCENARIO.NEW'
MANIFEST_FILE = 'MIGRATE.TXT'


def fail(message):
    sys.exit('ERROR: ' + message)


def describe(path):
    data = open(path, 'rb').read()
    return {
        'size': len(data),
        'crc32': zlib.crc32(data) & 0xFFFFFFFF,
        'byteSum': sum(data) & 0xFFFFFFFF,
        'sha256': hashlib.sha256(data).hexdigest(),
    }


def check_cortex_image(path, name, address, max_size, multiple_of_16):
    data = open(path, 'rb').read()
    if len(data) == 0 or len(data) > max_size:
        fail('%s: size %u is outside 1..%u' % (name, len(data), max_size))
    if multiple_of_16 and len(data) % 16:
        fail('%s: size %u is not a multiple of 16, the old bootloader would drop the last bytes' % (name, len(data)))
    stack, reset = struct.unpack_from('<II', data, 0)
    if not RAM_START < stack <= RAM_END:
        fail('%s: stack pointer 0x%08X is not in RAM' % (name, stack))
    if not (reset & 1) or not address <= (reset & ~1) < address + len(data):
        fail('%s: reset vector 0x%08X is not inside the image at 0x%08X' % (name, reset, address))


def check_esp_image(path, name, target):
    data = open(path, 'rb').read()
    if len(data) < 24 or data[0] != ESP_IMAGE_MAGIC:
        fail('%s: not an ESP application image' % name)
    chip_id = struct.unpack_from('<H', data, 12)[0]
    if chip_id != ESP_CHIP_IDS[target]:
        fail('%s: chip id 0x%04X, expected 0x%04X (%s)' % (name, chip_id, ESP_CHIP_IDS[target], target))


def write_json(path, content):
    with open(path, 'w', encoding='ascii', newline='\n') as file:
        json.dump(content, file, indent=4)
        file.write('\n')


def scenario(first, second):
    def step(device, file_name):
        return {'updateDeviceName': device, 'fileName': file_name, 'minimumRequiredVersion': '0.0.0.0', 'updateStatus': 0, 'allowSkip': True}
    return {
        'scenarioVersion': 'MIG-1',
        'updateSteps': [
            step('LTE module', BRIDGE_FILES[first]),
            step('LTE module', BRIDGE_FILES[second]),
            step('LTE DS module', BRIDGE_FILES['esp32s3']),
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--bootloader', required=True)
    parser.add_argument('--firmware', required=True)
    parser.add_argument('--bridge-esp32', required=True)
    parser.add_argument('--bridge-esp32s3', required=True)
    parser.add_argument('--firmware-version', default='3.2.0.0')
    parser.add_argument('--rollback-version', default='3.1.6.3')
    parser.add_argument('--rollback-image')
    parser.add_argument('--note', action='append', default=[])
    args = parser.parse_args()

    bootloader_name = 'BL_%s.BIN' % args.firmware_version
    firmware_name = 'MB_%s.BIN' % args.firmware_version
    rollback_name = '%s.bin' % args.rollback_version

    check_cortex_image(args.bootloader, 'bootloader', 0x08000000, BOOTLOADER_MAX_SIZE, False)
    check_cortex_image(args.firmware, 'firmware', FIRMWARE_ADDRESS, FIRMWARE_MAX_SIZE, True)
    check_esp_image(args.bridge_esp32, BRIDGE_FILES['esp32'], 'esp32')
    check_esp_image(args.bridge_esp32s3, BRIDGE_FILES['esp32s3'], 'esp32s3')
    if args.rollback_image:
        check_cortex_image(args.rollback_image, 'rollback image', FIRMWARE_ADDRESS, FLASH_END - FIRMWARE_ADDRESS, False)

    out = args.out
    folders = {name: os.path.join(out, name) for name in ('sd-root', 'sd-root-single-sim', 'sd-root-dual-sim', 'trigger')}
    if os.path.exists(out):
        shutil.rmtree(out)
    for folder in folders.values():
        os.makedirs(folder)

    files = {}

    def add(folder, name, source=None):
        path = os.path.join(folders[folder], name)
        if source:
            shutil.copyfile(source, path)
        files['%s/%s' % (folder, name)] = describe(path)
        return files['%s/%s' % (folder, name)]

    bootloader = add('sd-root', bootloader_name, args.bootloader)
    add('sd-root', BRIDGE_FILES['esp32'], args.bridge_esp32)
    add('sd-root', BRIDGE_FILES['esp32s3'], args.bridge_esp32s3)
    if args.rollback_image:
        add('sd-root', rollback_name, args.rollback_image)
    firmware = add('trigger', firmware_name, args.firmware)

    manifest = {
        'state': 'staged',
        'bootloader': {'file': bootloader_name, 'size': bootloader['size'], 'crc32': bootloader['crc32']},
        'rollback': {'file': rollback_name, 'version': args.rollback_version},
        'scenario': SCENARIO_FILE,
        'moveToUpdates': [BRIDGE_FILES['esp32'], BRIDGE_FILES['esp32s3']],
    }
    assert len(manifest['moveToUpdates']) <= MAX_MOVED_FILES

    for folder, order in (('sd-root-single-sim', ('esp32', 'esp32s3')), ('sd-root-dual-sim', ('esp32s3', 'esp32'))):
        write_json(os.path.join(folders[folder], SCENARIO_FILE), scenario(*order))
        add(folder, SCENARIO_FILE)
        write_json(os.path.join(folders[folder], MANIFEST_FILE), manifest)
        add(folder, MANIFEST_FILE)

    write_json(os.path.join(out, 'package.json'), {
        'firmwareVersion': args.firmware_version,
        'rollback': {'file': rollback_name, 'version': args.rollback_version, 'included': bool(args.rollback_image)},
        'trigger': {'deviceName': 'Mainboard', 'file': firmware_name, 'fileLength': firmware['size'], 'fileCrc': firmware['byteSum']},
        'notes': args.note,
        'files': files,
    })

    for name in sorted(files):
        info = files[name]
        print('%-34s %8u bytes  crc32 %10u  byte sum %10u' % (name, info['size'], info['crc32'], info['byteSum']))
    print('trigger: fileLength %u, fileCrc %u' % (firmware['size'], firmware['byteSum']))


if __name__ == '__main__':
    main()
