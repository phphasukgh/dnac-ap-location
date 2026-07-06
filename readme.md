# DNAC AP Location Manager

Python automation tool for managing Cisco Catalyst Center Access Point locations and positions.

## Features

- Two operation modes for AP location/position workflows
- Bulk AP processing from CSV input
- Automatic device/site lookups and task monitoring
- Position update support with X/Y/Z coordinates
- Uses the shared client implementation from shared_utils/catc_restapi_lib.py
- Saves supported AP model data to map_supported_ap_data.json

## Requirements

- Python 3.x
- Cisco Catalyst Center access
- Python packages in requirements.txt

## Installation

```bash
pip install -r requirements.txt
```

## Operation Modes

### 1. Move AP Location (move_ap_location)

Moves APs across floors/sites and manages planned AP data as part of the workflow.

### 2. Move AP Position (move_ap_position)

Updates AP position on map using New X/New Y/New Z values.

## Usage

### Move AP Location

```bash
python dnac-ap-location.py --file devices_map.csv --dnac-ip <DNAC_IP> --username <USERNAME> --option move_ap_location
```

### Move AP Position

```bash
python dnac-ap-location.py --file devices_map.csv --dnac-ip <DNAC_IP> --username <USERNAME> --option move_ap_position
```

### Command Line Arguments

| Argument | Required | Description |
|---|---|---|
| -f, --file | Yes | Path to CSV input file |
| --dnac-ip | No | Catalyst Center IP (prompted if omitted) |
| --dnac-port | No | Catalyst Center port (default: 443) |
| --username | No | Username (prompted if omitted) |
| --option | Yes | move_ap_location or move_ap_position |

## CSV Notes

- The script validates CSV columns before processing.
- Sample input file: devices_map.csv
- For move_ap_position, input uses Device Name, New Floor, and fields starting from New X.
- For move_ap_location, input uses all options starting from New X (New X through antenna_elevation2).

## Output

- Runtime logs are written based on log_setup configuration.
- Supported AP metadata is written to map_supported_ap_data.json.
- The script currently does not guarantee a consolidated output CSV file in all paths.

## License

Copyright (c) 2021 Cisco and/or its affiliates.
This software is licensed to you under the terms of the Cisco Sample
Code License, Version 1.1 (the "License"). You may obtain a copy of the
License at
               https://developer.cisco.com/docs/licenses
All use of the material herein must be in accordance with the terms of
the License. All rights not expressly granted by the License are
reserved. Unless required by applicable law or agreed to separately in
writing, software distributed under the License is distributed on an "AS
IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express
or implied.