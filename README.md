# FitDays ER307UWB for Home Assistant

Custom integration for the FitDays / Welland **ER307UWB** smart body tape
measure. It guides you through a measuring session, one body part at a time,
and stores each measurement in its own sensor.

> **Requires `er307-bridge`**, a separate program that talks Bluetooth to the
> tape and sends the readings to Home Assistant over the local network.
> The bridge is not part of this repository yet, and the integration does not
> work without it.
>
> Requires Home Assistant **2025.3.0** or newer.

## Installation

### Marketplace / HACS (custom repository)

HACS became the built-in Marketplace in Home Assistant 2026.11. On older
versions, do the same in HACS.

1. Add `https://github.com/lilfire/ha-er307uwb` as a custom repository, category *Integration*.
2. Install **FitDays ER307UWB Smart Tape Measure**.
3. Restart Home Assistant.

### Manual

Copy `custom_components/er307uwb` to `<config>/custom_components/er307uwb` and
restart Home Assistant.

### Setup

Start `er307-bridge` first. Home Assistant discovers it on the network and
shows it under *Settings → Devices & services*. Confirm, and the two are paired
automatically.

If it is not discovered, choose *Add integration → FitDays ER307UWB Smart Tape
Measure* and enter the host and port of the bridge (default port 8765).

The tape itself appears as a device the first time the bridge sees it.

## Measuring

1. Wake the tape. A session starts at the first body part.
2. Measure the part shown by *Measure now* and press **Confirm** on the tape.
   The value is stored and the session moves on to the next part.
3. To skip a part, press **Confirm** with the tape retracted, or use the
   *Skip body part* button.

The order is neck, shoulders, chest, waist, hips, left upper arm, left forearm,
right upper arm, right forearm, left thigh, left calf, right thigh, right calf.

## Entities

| Entity | Description |
|---|---|
| One sensor per body part | Latest measurement in cm, kept across restarts. Attributes: `measured_at`, `source`, `part` |
| Last measurement | Latest measurement of any part |
| Live length | Current length while the tape is awake, otherwise unavailable |
| Session | `idle`, `active` or `done`, with progress in the attributes |
| Measure now | The part the next Confirm is stored on. Select another part to jump to it |
| Skip body part | Moves on to the next part |
| Restart session | Starts again from the first part |
| Connected | On while the tape is awake and connected to the bridge |
| Bridge connected | On while Home Assistant is connected to the bridge |

## Options

Under *Configure* on the integration:

| Option | Default |
|---|---|
| Body parts to measure | All 13 |
| Start a new session after inactivity | 3 min |
| Also record when the length is held still | Off |
| Seconds the length must be still | 3 s |
| Minimum length | 5 cm |
| Minimum change between measurements | 0.5 cm |

## Event: `er307uwb_measurement`

Fired for every recorded measurement, for use in automations:

| Field | Description |
|---|---|
| `device_id` | The tape's device in Home Assistant |
| `address` | The tape's Bluetooth address |
| `part` | Body part, e.g. `waist`, or empty when the session was already done |
| `length_cm` | Length in cm |
| `source` | `device` (Confirm button) or `stable` (held still) |

## Pairing again

A bridge is paired with one Home Assistant at a time. To pair it again, delete
`~/.config/er307-bridge/state.json` on the computer running the bridge and
restart the bridge.

## Releasing

Increase `version` in `custom_components/er307uwb/manifest.json` and push to
`main`. The release is published automatically once validation passes.
