from log_setup import log_setup
from dnac_restapi_lib import rest_api_lib
import atexit
import getpass
import json
import time
import csv
import argparse
import logging
import sys
import shutil


def _log_program_end():
    logging.info('Program ended')


def _print_status_line(message):
    """Print a carriage-return status line and clear trailing leftovers."""
    width = shutil.get_terminal_size((120, 20)).columns
    safe_width = max(width - 1, 1)
    text = str(message)[:safe_width].ljust(safe_width)
    print(f'\r{text}', end='', flush=True)


def load_and_save_map_supported_ap_data(dnac, output_file='map_supported_ap_data.json'):
    """Fetch map supported AP data from DNAC and persist it as JSON."""
    _print_query_inputs('get_map_supported_access_points')
    map_supported_ap_data = dnac.get_map_supported_access_points()
    if map_supported_ap_data is None:
        map_supported_ap_data = []

    try:
        with open(output_file, 'w', encoding='utf-8') as json_file:
            json.dump(map_supported_ap_data, json_file, indent=2)
        logging.info(f'Saved map supported AP data to {output_file}')
    except Exception as e:
        logging.error(f'Error saving {output_file}: {e}', exc_info=True)

    return map_supported_ap_data


def read_and_validate_csv_rows(csv_file):
    """Read CSV rows, validate by column spec, and return validated rows."""
    validation_spec = {
        'Device Name': {'required': True, 'type': str},
        'Existing Floor': {'required': False, 'type': str},
        'New Floor': {'required': True, 'type': str},
        'New X': {'required': False, 'type': float},
        'New Y': {'required': False, 'type': float},
        'New Z': {'required': False, 'type': float},
        'type': {'required': False, 'type': str},
        'band0': {'required': False, 'type': float},
        'channel0': {'required': False, 'type': float},
        'tx_power0': {'required': False, 'type': float},
        'antenna_name0': {'required': False, 'type': str},
        'antenna_azimuth0': {'required': False, 'type': float},
        'antenna_elevation0': {'required': False, 'type': float},
        'band1': {'required': False, 'type': float},
        'channel1': {'required': False, 'type': float},
        'tx_power1': {'required': False, 'type': float},
        'antenna_name1': {'required': False, 'type': str},
        'antenna_azimuth1': {'required': False, 'type': float},
        'antenna_elevation1': {'required': False, 'type': float},
        'band2': {'required': False, 'type': float},
        'channel2': {'required': False, 'type': float},
        'tx_power2': {'required': False, 'type': float},
        'antenna_name2': {'required': False, 'type': str},
        'antenna_azimuth2': {'required': False, 'type': float},
        'antenna_elevation2': {'required': False, 'type': float},
    }

    try:
        with open(csv_file, 'r', encoding='utf-8-sig') as file:
            reader = csv.DictReader(file)
            fieldnames = reader.fieldnames or []

            if not fieldnames:
                logging.error('CSV validation failed: header row is missing or empty')
                return []

            missing_required_columns = [
                column_name
                for column_name, spec in validation_spec.items()
                if spec['required'] and column_name not in fieldnames
            ]
            if missing_required_columns:
                logging.error(
                    f'CSV validation failed: missing required columns: {", ".join(missing_required_columns)}'
                )
                logging.debug(f'CSV columns found: {", ".join(fieldnames)}')
                return []

            validated_rows = []
            invalid_row_count = 0

            for row_number, row in enumerate(reader, start=2):
                validated_row = {}
                row_has_errors = False

                for column_name, spec in validation_spec.items():
                    raw_value = row.get(column_name, '')
                    raw_value = raw_value.strip() if isinstance(raw_value, str) else raw_value

                    if raw_value in [None, '']:
                        if spec['required']:
                            logging.error(
                                f'Row {row_number}: missing required value for "{column_name}"'
                            )
                            row_has_errors = True
                        validated_row[column_name] = ''
                        continue

                    expected_type = spec['type']
                    if expected_type is float:
                        try:
                            validated_row[column_name] = float(raw_value)
                        except (TypeError, ValueError):
                            logging.warning(
                                f'Row {row_number}: invalid float for "{column_name}": {raw_value}'
                            )
                            validated_row[column_name] = ''
                    elif expected_type is str:
                        validated_row[column_name] = str(raw_value)
                    else:
                        validated_row[column_name] = raw_value

                for key, value in row.items():
                    if key not in validated_row:
                        validated_row[key] = value.strip() if isinstance(value, str) else value

                if row_has_errors:
                    invalid_row_count += 1
                    continue

                validated_rows.append(validated_row)

            if invalid_row_count > 0:
                logging.warning(
                    f'CSV validation completed with {invalid_row_count} invalid row(s) skipped'
                )
            logging.info(
                f'CSV validation completed: {len(validated_rows)} valid row(s) ready for processing'
            )

            return validated_rows
    except Exception as e:
        logging.error(f'Error reading/validating CSV file {csv_file}: {e}', exc_info=True)
        return []


def _values_equal(expected_value, actual_value):
    if expected_value in [None, ''] and actual_value in [None, '']:
        return True

    expected_is_number = isinstance(expected_value, (int, float))
    actual_is_number = isinstance(actual_value, (int, float))
    if expected_is_number and actual_is_number:
        return abs(float(expected_value) - float(actual_value)) < 0.000001

    return str(expected_value).strip() == str(actual_value).strip()


def _compare_expected_vs_actual(expected_obj, actual_obj, base_path=''):
    differences = []

    if isinstance(expected_obj, dict):
        if not isinstance(actual_obj, dict):
            differences.append(f'{base_path or "root"}: expected dict but got {type(actual_obj).__name__}')
            return differences

        for key, expected_value in expected_obj.items():
            path = f'{base_path}.{key}' if base_path else key
            if key not in actual_obj:
                differences.append(f'{path}: missing in API output')
                continue
            differences.extend(_compare_expected_vs_actual(expected_value, actual_obj.get(key), path))
        return differences

    if isinstance(expected_obj, list):
        if not isinstance(actual_obj, list):
            differences.append(f'{base_path or "root"}: expected list but got {type(actual_obj).__name__}')
            return differences

        if len(expected_obj) != len(actual_obj):
            differences.append(
                f'{base_path or "root"}: list length differs (expected={len(expected_obj)}, actual={len(actual_obj)})'
            )

        compare_count = min(len(expected_obj), len(actual_obj))
        for index in range(compare_count):
            path = f'{base_path}[{index}]' if base_path else f'[{index}]'
            differences.extend(_compare_expected_vs_actual(expected_obj[index], actual_obj[index], path))
        return differences

    if not _values_equal(expected_obj, actual_obj):
        differences.append(
            f'{base_path or "value"}: expected={expected_obj!r}, actual={actual_obj!r}'
        )

    return differences


def _print_query_inputs(action_name, **query_vars):
    query_parts = [f'{key}={value!r}' for key, value in query_vars.items()]
    query_text = ', '.join(query_parts) if query_parts else 'no query variables'
    print(f'  -> Query {action_name}: {query_text}')
    logging.debug(f'Query {action_name}: {query_text}')


def main():
    DEV_STOP_AFTER_UNASSIGN_VERIFY = True  # Set to True to stop workflow
    DEBUG_LEVEL = 'DEBUG'
    LOG_FILE = 'application_run.log'
    DNAC_PORT = '443'
    parser = argparse.ArgumentParser(
        description='Assign AP to Location in Cisco Catalyst Center based on CSV input',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
    python dnac-ap-location.py -f devices.csv --dnac-ip 192.168.1.100 --username admin
        '''
    )
    
    parser.add_argument(
        '-f', '--file',
        type=str,
        required=True,
        help='Path to CSV file containing device names'
    )
    
    parser.add_argument(
        '--dnac-ip',
        type=str,
        help='DNA Center IP address (if not provided, will prompt)'
    )
    
    parser.add_argument(
        '--dnac-port',
        type=str,
        default=DNAC_PORT,
        help=f'DNA Center port (default: {DNAC_PORT})'
    )
    
    parser.add_argument(
        '--username',
        type=str,
        help='DNA Center username (if not provided, will prompt)'
    )
    
    parser.add_argument(
        '--option',
        type=str,
        choices=['move_ap_location', 'move_ap_position'],
        help=(
            'Operation mode: '
            'move_ap_location - Move AP location to new site/floor or current site/floor with updated X/Y coordinates; '
            'move_ap_position - Move AP position (X/Y/Z) based on CSV input'
        )
    )
    
    args = parser.parse_args()
    
    log_setup(DEBUG_LEVEL, LOG_FILE)
    logging.info('Program started')
    atexit.register(_log_program_end)
    
    # Check if CSV file exists
    try:
        with open(args.file, 'r') as f:
            pass
    except FileNotFoundError:
        print(f'Error: CSV file "{args.file}" not found.')
        logging.debug(f'Error: CSV file "{args.file}" not found.')
        sys.exit(1)
    except Exception as e:
        print(f'Error accessing CSV file: {e}')
        logging.debug(f'Error accessing CSV file: {e}')
        sys.exit(1)

    # Get DNA Center credentials
    dnac_ip = args.dnac_ip or input(f'Enter DNAC IP: ')
    dnac_port = args.dnac_port
    username = args.username or input('Enter DNAC username: ')
    password = getpass.getpass('Enter DNAC password: ')
    print('\nConnecting to DNA Center...', end='', flush=True)
    # Initialize DNA Center connection
    dnac = rest_api_lib(dnac_ip, dnac_port, username, password)
    print('\rConnected to DNA Center.          ')
    print('=' * 80 + '\n')
    
    # Read supported access points data and save locally
    map_supported_ap_data = load_and_save_map_supported_ap_data(dnac)
    

    if args.option == 'move_ap_location':
        print('Operation Mode: Move AP to New Map after Location Change\n')
        logging.debug('Operation Mode: Move AP to New Map after Location Change')

        resulta_data = move_ap_location_from_csv(dnac, args.file, map_supported_ap_data)
    elif args.option == 'move_ap_position':
        print('Operation Mode: Move AP Position from CSV\n')
        logging.debug('Operation Mode: Move AP Position from CSV')

        resulta_data = move_ap_position_from_csv(dnac, args.file, map_supported_ap_data)

def move_ap_position_from_csv(dnac, csv_file, map_supported_ap_data):
    # Placeholder for the actual implementation of moving AP position from CSV
    # This function should contain the logic to read the CSV, process each row,
    # and perform the necessary API calls to move the APs to their new positions.
    print(f'\nReading AP mapping from CSV file: {csv_file}')
    logging.debug(f'Reading AP mapping from CSV file: {csv_file}')

    validated_input_ap_rows = read_and_validate_csv_rows(csv_file)
    logging.debug(f'Validated input AP row count: {len(validated_input_ap_rows)}')

    total_rows = len(validated_input_ap_rows)
    if total_rows == 0:
        print('No valid AP rows found after validation.')
        logging.debug('No valid AP rows found after validation.')
        return []

    print(f'\nFound {total_rows} validated AP row(s). Querying device details...')
    logging.debug(f'Found {total_rows} validated AP row(s). Querying device details...')

    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        device_name = str(ap_row.get('Device Name', '')).strip()
        print(f'[{index}/{total_rows}] Querying device detail for AP: {device_name}')
        logging.debug(f'[{index}/{total_rows}] Querying device detail for AP: {device_name}')

        if not device_name:
            print('  ! Skipped: missing Device Name')
            logging.debug('  ! Skipped: missing Device Name')
            ap_row['Get Device Status'] = 'Failed: Missing Device Name'
            continue

        device_detail = dnac.get_device_detail(identifier='nwDeviceName', searchBy=device_name)

        if device_detail is not None:
            device_uuid = device_detail.get('nwDeviceId', '')
            mgmt_ip = device_detail.get('managementIpAddr', '')
            location = device_detail.get('location', '')
            ethernet_mac = device_detail.get('ethernetMac', '')

            ap_row['Device UUID'] = device_uuid
            ap_row['Device IP'] = mgmt_ip
            ap_row['Runtime Floor'] = location
            ap_row['MAC Address'] = ethernet_mac
            ap_row['Get Device Status'] = 'Success'

            print(
                f'  ✓ Found: UUID={device_uuid}, MAC={ethernet_mac}'
            )
            logging.debug(
                f'  [OK] Found: UUID={device_uuid}, IP={mgmt_ip}, '
                f'Location={location}, MAC={ethernet_mac}'
            )
        else:
            print(f'  ✗ Not Found: {device_name}')
            logging.debug(f'  [FAIL] Not Found: {device_name}')
            ap_row['Get Device Status'] = 'Not Found'

    device_lookup_success = sum(1 for r in validated_input_ap_rows if r.get('Get Device Status') == 'Success')
    device_lookup_not_found = sum(1 for r in validated_input_ap_rows if r.get('Get Device Status') == 'Not Found')
    logging.info(
        f'Device detail lookup summary: success={device_lookup_success}, not_found={device_lookup_not_found}, total={total_rows}'
    )

    # Remove rows that failed get_device_detail so they are ignored by all later steps.
    filtered_out_count = 0
    processable_rows = []
    for ap_row in validated_input_ap_rows:
        if str(ap_row.get('Get Device Status', '')).strip().upper() == 'SUCCESS':
            processable_rows.append(ap_row)
        else:
            filtered_out_count += 1

    if filtered_out_count > 0:
        print(
            f'Filtering out {filtered_out_count} row(s) that failed get_device_detail; '
            'they will be ignored in subsequent steps.'
        )
        logging.debug(
            f'Filtering out {filtered_out_count} row(s) that failed get_device_detail before next steps.'
        )

    validated_input_ap_rows = processable_rows
    total_rows = len(validated_input_ap_rows)

    if total_rows == 0:
        print('No devices found in system after get_device_detail. Exiting workflow.')
        logging.debug('No devices found in system after get_device_detail. Exiting workflow.')
        return True

    # Cache and resolve all floor locations used by validated rows
    unique_locations = set()
    for ap_row in validated_input_ap_rows:
        existing_floor = str(ap_row.get('Existing Floor', '')).strip()
        new_floor = str(ap_row.get('New Floor', '')).strip()
        runtime_floor = str(ap_row.get('Runtime Floor', '')).strip()
        if existing_floor:
            unique_locations.add(existing_floor)
        if new_floor:
            unique_locations.add(new_floor)
        if runtime_floor:
            unique_locations.add(runtime_floor)

    site_id_cache = {}
    if unique_locations:
        print(f'\nResolving Site IDs for {len(unique_locations)} unique location(s)...')
        logging.debug(f'Resolving Site IDs for {len(unique_locations)} unique location(s)...')

        for location in sorted(unique_locations):
            _print_query_inputs('get_siteid_by_name', site_name=location)
            site_id = dnac.get_siteid_by_name(site_name=location)
            site_id_cache[location] = site_id
            if site_id:
                print(f'  Found: {site_id}')
                logging.debug(f'[OK] Resolved Site ID: {location} -> {site_id}')
            else:
                print('  Found: N/A (site_id not found)')
                logging.debug(f'[FAIL] Could not resolve Site ID for location: {location}')

    for ap_row in validated_input_ap_rows:
        existing_floor = str(ap_row.get('Existing Floor', '')).strip()
        new_floor = str(ap_row.get('New Floor', '')).strip()
        runtime_floor = str(ap_row.get('Runtime Floor', '')).strip()
        ap_row['Existing Floor ID'] = site_id_cache.get(existing_floor, '') if existing_floor else ''
        ap_row['New Floor ID'] = site_id_cache.get(new_floor, '') if new_floor else ''
        ap_row['Runtime Floor ID'] = site_id_cache.get(runtime_floor, '') if runtime_floor else ''
        logging.debug(
            'Floor mapping: '
            f'Device Name={ap_row.get("Device Name", "")}, '
            f'Existing Floor={existing_floor}, Existing Floor ID={ap_row.get("Existing Floor ID", "")}, '
            f'New Floor={new_floor}, New Floor ID={ap_row.get("New Floor ID", "")}, '
            f'Runtime Floor={runtime_floor}, Runtime Floor ID={ap_row.get("Runtime Floor ID", "")}'
        )

        if runtime_floor and not ap_row.get('Runtime Floor ID'):
            logging.warning(
                f'Runtime floor ID missing for Device Name={ap_row.get("Device Name", "")}, Runtime Floor={runtime_floor}'
            )

    # Retrieve runtime AP position/radios using runtime floor and hostname
    print('\nRetrieving runtime AP position and radios...')
    logging.debug('Retrieving runtime AP position and radios...')
    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        hostname = str(ap_row.get('Device Name', '')).strip()
        runtime_floor_id = str(ap_row.get('Runtime Floor ID', '')).strip()
        ap_row['Runtime AP Position and Radios'] = {}

        if not hostname or not runtime_floor_id:
            logging.debug(
                f'[{index}/{total_rows}] Skip runtime AP position lookup: '
                f'hostname="{hostname}", floor_id="{runtime_floor_id}"'
            )
            continue

        runtime_ap_position = dnac.get_access_points_positions(floor_id=runtime_floor_id, name=hostname)
        if runtime_ap_position is not None:
            ap_data = (
                runtime_ap_position[0]
                if isinstance(runtime_ap_position, list) and len(runtime_ap_position) > 0
                else runtime_ap_position
            )
            ap_row['Runtime AP Position and Radios'] = ap_data if isinstance(ap_data, dict) else {}
            print(f'[{index}/{total_rows}] ✓ Retrieved runtime AP position/radios for {hostname}')
            logging.debug(f'[{index}/{total_rows}] [OK] Retrieved runtime AP position/radios for {hostname}')
        else:
            print(f'[{index}/{total_rows}] ✗ Could not retrieve runtime AP position/radios for {hostname}')
            logging.debug(f'[{index}/{total_rows}] [FAIL] Could not retrieve runtime AP position/radios for {hostname}')

    runtime_position_found = sum(
        1 for r in validated_input_ap_rows if isinstance(r.get('Runtime AP Position and Radios'), dict) and r.get('Runtime AP Position and Radios')
    )
    logging.info(
        f'Runtime AP position retrieval summary: found={runtime_position_found}, missing={total_rows - runtime_position_found}, total={total_rows}'
    )

    # Build New AP position payload object per validated row
    print('\nBuilding New AP position payloads...')
    logging.debug('Building New AP position payloads...')
    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        runtime_ap_data = ap_row.get('Runtime AP Position and Radios', {})
        runtime_radios = runtime_ap_data.get('radios', []) if isinstance(runtime_ap_data, dict) else []
        radios_payload = []
        for radio_index in range(3):
            band = ap_row.get(f'band{radio_index}', '')
            channel = ap_row.get(f'channel{radio_index}', '')
            tx_power = ap_row.get(f'tx_power{radio_index}', '')
            antenna_name = ap_row.get(f'antenna_name{radio_index}', '')
            antenna_azimuth = ap_row.get(f'antenna_azimuth{radio_index}', '')
            antenna_elevation = ap_row.get(f'antenna_elevation{radio_index}', '')

            has_radio_data = any(
                value not in [None, '']
                for value in [band, channel, tx_power, antenna_name, antenna_azimuth, antenna_elevation]
            )
            if not has_radio_data:
                continue

            runtime_radio_id = ''
            if isinstance(runtime_radios, list) and radio_index < len(runtime_radios):
                runtime_radio = runtime_radios[radio_index]
                if isinstance(runtime_radio, dict):
                    runtime_radio_id = str(runtime_radio.get('id', '')).strip()

            radio_payload = {
                'id': runtime_radio_id,
                'antenna': {
                    'name': antenna_name,
                    'azimuth': antenna_azimuth,
                    'elevation': antenna_elevation,
                },
            }
            radios_payload.append(radio_payload)
            logging.debug(
                f'[{index}/{total_rows}] Added radio payload index={radio_index} for Device Name={ap_row.get("Device Name", "")}: '
                f'band={band}, channel={channel}, txPower={tx_power}, antennaName={antenna_name}, '
                f'radio_id={runtime_radio_id or "N/A"}'
            )

        ap_row['New AP Position'] = {
            'id': ap_row.get('Device UUID', ''),
            'position': {
                'x': ap_row.get('New X', ''),
                'y': ap_row.get('New Y', ''),
                'z': ap_row.get('New Z', ''),
            },
            'radios': radios_payload,
        }
        logging.debug(
            f'[{index}/{total_rows}] New AP Position created for Device Name={ap_row.get("Device Name", "")}: '
            f'radios_count={len(radios_payload)}, has_mac={bool(ap_row.get("MAC Address"))}'
        )

    # Verify move_ap_position precondition using cached runtime data only.
    # A row is valid when:
    # 1) Runtime Floor ID == New Floor ID
    # 2) Runtime AP Position and Radios has both position and radios data
    print('\nVerifying move_ap_position row validity from cached runtime data...')
    logging.debug('Verifying move_ap_position row validity from cached runtime data...')

    valid_count = 0
    invalid_count = 0

    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        device_name = str(ap_row.get('Device Name', '')).strip()
        runtime_floor = str(ap_row.get('Runtime Floor', '')).strip()
        new_floor = str(ap_row.get('New Floor', '')).strip()
        runtime_floor_id = str(ap_row.get('Runtime Floor ID', '')).strip()
        new_floor_id = str(ap_row.get('New Floor ID', '')).strip()
        runtime_obj = ap_row.get('Runtime AP Position and Radios', {})

        ap_row['Position-Only Floor Verify Status'] = ap_row.get('Position-Only Floor Verify Status', '')
        ap_row['Move AP Position Valid'] = ap_row.get('Move AP Position Valid', 'No')

        if not device_name:
            invalid_count += 1
            ap_row['Move AP Position Valid'] = 'No'
            ap_row['Position-Only Floor Verify Status'] = 'Invalid: Missing Device Name'
            ap_row['New AP Position'] = {}
            continue

        if not runtime_floor_id or not new_floor_id:
            invalid_count += 1
            ap_row['Move AP Position Valid'] = 'No'
            ap_row['Position-Only Floor Verify Status'] = 'Invalid: Missing Runtime/New Floor ID'
            ap_row['New AP Position'] = {}
            print(f'[{index}/{total_rows}] ✗ Invalid for move_ap_position: {device_name} (missing floor id)')
            continue

        if runtime_floor_id != new_floor_id:
            invalid_count += 1
            ap_row['Move AP Position Valid'] = 'No'
            ap_row['Position-Only Floor Verify Status'] = (
                f'Invalid: runtime_floor={runtime_floor}, new_floor={new_floor}'
            )
            ap_row['New AP Position'] = {}
            print(
                f'[{index}/{total_rows}] ✗ Invalid for move_ap_position: {device_name} | '
                f'runtime_floor={runtime_floor} | new_floor={new_floor}'
            )
            continue

        has_runtime_obj = isinstance(runtime_obj, dict) and bool(runtime_obj)
        runtime_position = runtime_obj.get('position', {}) if has_runtime_obj else {}
        runtime_radios = runtime_obj.get('radios', []) if has_runtime_obj else []

        has_position = (
            isinstance(runtime_position, dict)
            and runtime_position.get('x') is not None
            and runtime_position.get('y') is not None
            and runtime_position.get('z') is not None
        )
        has_radios = isinstance(runtime_radios, list) and len(runtime_radios) > 0

        if has_position and has_radios:
            valid_count += 1
            ap_row['Move AP Position Valid'] = 'Yes'
            ap_row['Position-Only Floor Verify Status'] = 'Valid: floor aligned with runtime position/radios'
            print(f'[{index}/{total_rows}] ✓ Valid for move_ap_position: {device_name}')
        else:
            invalid_count += 1
            ap_row['Move AP Position Valid'] = 'No'
            ap_row['Position-Only Floor Verify Status'] = 'Invalid: Missing runtime position and/or radios'
            ap_row['New AP Position'] = {}
            print(
                f'[{index}/{total_rows}] ✗ Invalid for move_ap_position: {device_name} '
                '(missing runtime position and/or radios)'
            )

    print(
        f'move_ap_position validity summary: '
        f'valid={valid_count}/{total_rows}, invalid={invalid_count}/{total_rows}'
    )
    logging.debug(
        f'move_ap_position validity summary: '
        f'valid={valid_count}/{total_rows}, invalid={invalid_count}/{total_rows}'
    )

    # Edit AP positions for valid rows only (group by floor, max 100 per API call)
    print('\nEditing AP positions by floor for valid move_ap_position rows...')
    logging.debug('Editing AP positions by floor for valid move_ap_position rows...')

    floor_payload_map = {}
    floor_row_map = {}

    for ap_row in validated_input_ap_rows:
        ap_row['Move AP Position Edit Status'] = ap_row.get('Move AP Position Edit Status', '')
        ap_row['Move AP Position Edit Task ID'] = ap_row.get('Move AP Position Edit Task ID', '')

        is_valid = str(ap_row.get('Move AP Position Valid', 'No')).strip().upper() == 'YES'
        floor_id = str(ap_row.get('New Floor ID', '')).strip()
        new_ap_position = ap_row.get('New AP Position')

        if not is_valid:
            if not ap_row['Move AP Position Edit Status']:
                ap_row['Move AP Position Edit Status'] = 'Skipped: Row not valid for move_ap_position'
            if not ap_row['Move AP Position Edit Task ID']:
                ap_row['Move AP Position Edit Task ID'] = 'N/A'
            continue

        if not floor_id:
            ap_row['Move AP Position Edit Status'] = 'Skipped: Missing New Floor ID'
            ap_row['Move AP Position Edit Task ID'] = 'N/A'
            continue

        if not isinstance(new_ap_position, dict) or not new_ap_position:
            ap_row['Move AP Position Edit Status'] = 'Skipped: Missing New AP Position payload'
            ap_row['Move AP Position Edit Task ID'] = 'N/A'
            continue

        floor_payload_map.setdefault(floor_id, []).append(new_ap_position)
        floor_row_map.setdefault(floor_id, []).append(ap_row)

    if floor_payload_map:
        print(f'\nPrepared AP position edit payloads for {len(floor_payload_map)} floor(s).')
        logging.debug(f'Prepared AP position edit payloads for {len(floor_payload_map)} floor(s).')

        for floor_id, floor_payloads in floor_payload_map.items():
            floor_rows = floor_row_map.get(floor_id, [])
            row_by_ap_id = {
                str(row.get('New AP Position', {}).get('id', '')).strip(): row
                for row in floor_rows
                if isinstance(row.get('New AP Position'), dict)
            }

            print('\n' + '-' * 80)
            print(f'Floor ID: {floor_id}')
            print(f'Total AP position payloads: {len(floor_payloads)}')
            logging.debug(f'Floor ID: {floor_id}, Total AP position payloads: {len(floor_payloads)}')

            batch_size = 100
            for batch_start in range(0, len(floor_payloads), batch_size):
                batch_payload = floor_payloads[batch_start:batch_start + batch_size]
                batch_number = (batch_start // batch_size) + 1

                print(f'\nBatch {batch_number}: Editing {len(batch_payload)} AP position(s)...')
                logging.debug(
                    f'Batch {batch_number}: Editing {len(batch_payload)} AP position(s) for floor {floor_id}'
                )

                edit_task_id = dnac.edit_access_points_positions(
                    floor_id=floor_id,
                    positions_data=batch_payload
                )

                batch_ap_ids = [str(item.get('id', '')).strip() for item in batch_payload]

                if not edit_task_id:
                    print('  ✗ Failed to create AP position edit task')
                    logging.debug('  [FAIL] Failed to create AP position edit task')
                    for ap_id in batch_ap_ids:
                        if ap_id in row_by_ap_id:
                            row_by_ap_id[ap_id]['Move AP Position Edit Status'] = 'Failed to create task'
                            row_by_ap_id[ap_id]['Move AP Position Edit Task ID'] = 'N/A'
                    continue

                print(f'  ✓ AP position edit task created: {edit_task_id}')
                logging.debug(f'  [OK] AP position edit task created: {edit_task_id}')
                for ap_id in batch_ap_ids:
                    if ap_id in row_by_ap_id:
                        row_by_ap_id[ap_id]['Move AP Position Edit Task ID'] = edit_task_id

                max_wait = 120
                poll_interval = 5
                start_time = time.time()
                batch_final_status = ''
                batch_error_msg = ''

                while time.time() - start_time < max_wait:
                    task_info = dnac.get_tasks_by_id(edit_task_id)

                    if task_info:
                        task_status = str(task_info.get('status', '')).upper()

                        if task_status == 'SUCCESS':
                            batch_final_status = 'Success'
                            print('  ✓ AP position edit completed successfully')
                            logging.debug('  [OK] AP position edit completed successfully')
                            break

                        if task_status == 'FAILURE':
                            task_detail = dnac.get_task_detail_by_id(edit_task_id)
                            detail_parts = []
                            if isinstance(task_detail, dict):
                                failure_reason = task_detail.get('failureReason')
                                progress = task_detail.get('progress')
                                error_code = task_detail.get('errorCode')
                                data = task_detail.get('data')

                                if failure_reason:
                                    detail_parts.append(f'failureReason={failure_reason}')
                                if progress:
                                    detail_parts.append(f'progress={progress}')
                                if error_code:
                                    detail_parts.append(f'errorCode={error_code}')
                                if data:
                                    detail_parts.append(f'data={data}')

                            if detail_parts:
                                batch_error_msg = '; '.join(detail_parts)
                            else:
                                batch_error_msg = task_info.get('failureReason', 'Unknown error')

                            batch_final_status = f'Failed: {batch_error_msg}'
                            print(f'  ✗ AP position edit failed: {batch_error_msg}')
                            logging.debug(f'  [FAIL] AP position edit failed: {batch_error_msg}')
                            break

                        print(f'  → Task status: {task_status}')
                        logging.debug(f'  -> Task status: {task_status}')
                        time.sleep(poll_interval)
                    else:
                        print('  ! Warning: Could not retrieve task status')
                        logging.debug('  ! Warning: Could not retrieve task status')
                        time.sleep(poll_interval)

                if not batch_final_status:
                    batch_final_status = 'Timeout'
                    print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                    logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')

                for ap_id in batch_ap_ids:
                    if ap_id in row_by_ap_id:
                        row_by_ap_id[ap_id]['Move AP Position Edit Status'] = batch_final_status
    else:
        print('No valid AP position payloads available to submit for move_ap_position.')
        logging.debug('No valid AP position payloads available to submit for move_ap_position.')

    successful_edit_rows = [
        row for row in validated_input_ap_rows
        if str(row.get('Move AP Position Edit Status', '')).strip().upper().startswith('SUCCESS')
    ]

    if not successful_edit_rows:
        print('\nAll AP position edit tasks failed (or no successful rows). Skipping final verification.')
        logging.debug('All AP position edit tasks failed (or no successful rows). Skipping final verification.')
        logging.debug(json.dumps(validated_input_ap_rows, indent=2))
        return True

    # Wait 1 minute before final verification to allow backend consistency
    wait_seconds = 60
    print('\nWaiting 1 minute before final position verification...')
    logging.debug('Waiting 1 minute before final position verification...')
    for remaining_seconds in range(wait_seconds, 0, -1):
        minutes, seconds = divmod(remaining_seconds, 60)
        _print_status_line(f'Continuing in {minutes:02d}:{seconds:02d} ...')
        time.sleep(1)
    _print_status_line('Continuing in 00:00 ... done.')

    # Final verification: confirm AP coordinates match New X/Y/Z for successful edit rows
    print('\nFinal verification: checking AP coordinates...')
    logging.debug('Final verification: checking AP coordinates...')

    for ap_row in validated_input_ap_rows:
        ap_row['Move AP Position Verify Status'] = ap_row.get('Move AP Position Verify Status', '')
        ap_row['Move AP Position Actual X'] = ap_row.get('Move AP Position Actual X', '')
        ap_row['Move AP Position Actual Y'] = ap_row.get('Move AP Position Actual Y', '')
        ap_row['Move AP Position Actual Z'] = ap_row.get('Move AP Position Actual Z', '')

    verify_rows = []
    for ap_row in validated_input_ap_rows:
        edit_status = str(ap_row.get('Move AP Position Edit Status', '')).strip().upper()
        has_required_fields = (
            str(ap_row.get('Device Name', '')).strip()
            and str(ap_row.get('New Floor ID', '')).strip()
        )

        if ap_row in successful_edit_rows and has_required_fields and edit_status.startswith('SUCCESS'):
            verify_rows.append(ap_row)
        elif not ap_row['Move AP Position Verify Status']:
            ap_row['Move AP Position Verify Status'] = 'Skipped: AP position edit not successful or missing required fields'

    if verify_rows:
        verify_poll_interval_seconds = 30
        verified_indexes = set()
        verify_round = 0
        total_verify_targets = len(verify_rows)

        print(f'Checking {total_verify_targets} AP row(s) for X/Y/Z verification...')
        logging.debug(f'Checking {total_verify_targets} AP row(s) for X/Y/Z verification...')

        while len(verified_indexes) < total_verify_targets:
            verify_round += 1
            logging.debug(f'Move AP position verification round {verify_round}')

            for row_index, ap_row in enumerate(verify_rows):
                if row_index in verified_indexes:
                    continue

                device_name = str(ap_row.get('Device Name', '')).strip()
                new_floor_id = str(ap_row.get('New Floor ID', '')).strip()

                expected_x = ap_row.get('New X', '')
                expected_y = ap_row.get('New Y', '')
                expected_z = ap_row.get('New Z', '')

                actual_x = 'N/A'
                actual_y = 'N/A'
                actual_z = 'N/A'

                position_output = dnac.get_access_points_positions(floor_id=new_floor_id, name=device_name)
                if isinstance(position_output, dict):
                    position_output = [position_output]
                elif not isinstance(position_output, list):
                    position_output = []

                matched_ap_position = None
                for candidate in position_output:
                    if not isinstance(candidate, dict):
                        continue
                    if str(candidate.get('name', '')).strip() == device_name:
                        matched_ap_position = candidate
                        break

                position_ok = False
                if isinstance(matched_ap_position, dict):
                    position_data = matched_ap_position.get('position', {})
                    if not isinstance(position_data, dict):
                        position_data = {}

                    actual_x = position_data.get('x', '')
                    actual_y = position_data.get('y', '')
                    actual_z = position_data.get('z', '')

                    x_ok = _values_equal(expected_x, actual_x)
                    y_ok = _values_equal(expected_y, actual_y)
                    z_ok = _values_equal(expected_z, actual_z)
                    position_ok = x_ok and y_ok and z_ok

                    if position_ok:
                        ap_row['Move AP Position Verify Status'] = 'Match'
                        verified_indexes.add(row_index)
                    else:
                        ap_row['Move AP Position Verify Status'] = (
                            f'Pending: expected=({expected_x},{expected_y},{expected_z}), '
                            f'actual=({actual_x},{actual_y},{actual_z})'
                        )
                else:
                    ap_row['Move AP Position Verify Status'] = 'Pending: AP position not visible'

                ap_row['Move AP Position Actual X'] = actual_x
                ap_row['Move AP Position Actual Y'] = actual_y
                ap_row['Move AP Position Actual Z'] = actual_z

            verified_count = len(verified_indexes)
            verified_percent = (verified_count / total_verify_targets) * 100
            position_match_count = sum(
                1
                for row in verify_rows
                if str(row.get('Move AP Position Verify Status', '')).strip().upper() == 'MATCH'
            )
            _print_status_line(
                f'  Progress: verified={verified_count}/{total_verify_targets} ({verified_percent:.2f}%) '
                f'| position_ok={position_match_count}/{total_verify_targets}'
            )
            logging.debug(
                f'Move AP position verification progress: {verified_count}/{total_verify_targets} '
                f'({verified_percent:.2f}%)'
            )

            if verified_count >= total_verify_targets:
                print('\n  ✓ Final verification complete: all target AP rows are verified')
                logging.debug('Final move_ap_position verification complete: all target AP rows are verified')
                print('  Final actual values (reference):')
                for row_index, ap_row in enumerate(verify_rows):
                    device_name = str(ap_row.get('Device Name', '')).strip()
                    actual_x = ap_row.get('Move AP Position Actual X', 'N/A')
                    actual_y = ap_row.get('Move AP Position Actual Y', 'N/A')
                    actual_z = ap_row.get('Move AP Position Actual Z', 'N/A')
                    position_ok = str(ap_row.get('Move AP Position Verify Status', '')).strip().upper() == 'MATCH'
                    print(
                        f'  [{row_index + 1}/{total_verify_targets}] {device_name} | '
                        f'position=({actual_x},{actual_y},{actual_z}) | position_ok={position_ok}'
                    )
                break

            for remaining_seconds in range(verify_poll_interval_seconds, 0, -1):
                minutes, seconds = divmod(remaining_seconds, 60)
                _print_status_line(f'  Next final verification poll in {minutes:02d}:{seconds:02d} ...')
                time.sleep(1)
            _print_status_line('  Next final verification poll in 00:00 ... running.')
    else:
        print('No rows qualified for final move_ap_position verification.')
        logging.debug('No rows qualified for final move_ap_position verification.')

    logging.debug(json.dumps(validated_input_ap_rows, indent=2))

    return True

def move_ap_location_from_csv(dnac, csv_file, map_supported_ap_data):
    # Placeholder for the actual implementation of moving AP location from CSV
    # This function should contain the logic to read the CSV, process each row,
    # and perform the necessary API calls to move the APs to their new locations.
    # Read CSV file
    print(f'\nReading AP mapping from CSV file: {csv_file}')
    logging.debug(f'Reading AP mapping from CSV file: {csv_file}')

    validated_input_ap_rows = read_and_validate_csv_rows(csv_file)
    logging.debug(f'Validated input AP row count: {len(validated_input_ap_rows)}')

    total_rows = len(validated_input_ap_rows)
    if total_rows == 0:
        print('No valid AP rows found after validation.')
        logging.debug('No valid AP rows found after validation.')
        return []

    print(f'\nFound {total_rows} validated AP row(s). Querying device details...')
    logging.debug(f'Found {total_rows} validated AP row(s). Querying device details...')

    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        device_name = str(ap_row.get('Device Name', '')).strip()
        print(f'[{index}/{total_rows}] Querying device detail for AP: {device_name}')
        logging.debug(f'[{index}/{total_rows}] Querying device detail for AP: {device_name}')

        if not device_name:
            print('  ! Skipped: missing Device Name')
            logging.debug('  ! Skipped: missing Device Name')
            ap_row['Get Device Status'] = 'Failed: Missing Device Name'
            continue

        device_detail = dnac.get_device_detail(identifier='nwDeviceName', searchBy=device_name)

        if device_detail is not None:
            device_uuid = device_detail.get('nwDeviceId', '')
            mgmt_ip = device_detail.get('managementIpAddr', '')
            location = device_detail.get('location', '')
            ethernet_mac = device_detail.get('ethernetMac', '')

            ap_row['Device UUID'] = device_uuid
            ap_row['Device IP'] = mgmt_ip
            ap_row['Runtime Floor'] = location
            ap_row['MAC Address'] = ethernet_mac
            ap_row['Get Device Status'] = 'Success'

            print(
                f'  ✓ Found: UUID={device_uuid}, MAC={ethernet_mac}'
            )
            logging.debug(
                f'  [OK] Found: UUID={device_uuid}, IP={mgmt_ip}, '
                f'Location={location}, MAC={ethernet_mac}'
            )
        else:
            print(f'  ✗ Not Found: {device_name}')
            logging.debug(f'  [FAIL] Not Found: {device_name}')
            ap_row['Get Device Status'] = 'Not Found'

    device_lookup_success = sum(1 for r in validated_input_ap_rows if r.get('Get Device Status') == 'Success')
    device_lookup_not_found = sum(1 for r in validated_input_ap_rows if r.get('Get Device Status') == 'Not Found')
    logging.info(
        f'Device detail lookup summary: success={device_lookup_success}, not_found={device_lookup_not_found}, total={total_rows}'
    )

    # Remove rows that failed get_device_detail so they are ignored by all later steps.
    filtered_out_count = 0
    processable_rows = []
    for ap_row in validated_input_ap_rows:
        if str(ap_row.get('Get Device Status', '')).strip().upper() == 'SUCCESS':
            processable_rows.append(ap_row)
        else:
            filtered_out_count += 1

    if filtered_out_count > 0:
        print(
            f'Filtering out {filtered_out_count} row(s) that failed get_device_detail; '
            'they will be ignored in subsequent steps.'
        )
        logging.debug(
            f'Filtering out {filtered_out_count} row(s) that failed get_device_detail before next steps.'
        )

    validated_input_ap_rows = processable_rows
    total_rows = len(validated_input_ap_rows)

    if total_rows == 0:
        print('No devices found in system after get_device_detail. Exiting workflow.')
        logging.debug('No devices found in system after get_device_detail. Exiting workflow.')
        return True

    # Cache and resolve all floor locations used by validated rows
    unique_locations = set()
    for ap_row in validated_input_ap_rows:
        existing_floor = str(ap_row.get('Existing Floor', '')).strip()
        new_floor = str(ap_row.get('New Floor', '')).strip()
        runtime_floor = str(ap_row.get('Runtime Floor', '')).strip()
        if existing_floor:
            unique_locations.add(existing_floor)
        if new_floor:
            unique_locations.add(new_floor)
        if runtime_floor:
            unique_locations.add(runtime_floor)

    site_id_cache = {}
    if unique_locations:
        print(f'\nResolving Site IDs for {len(unique_locations)} unique location(s)...')
        logging.debug(f'Resolving Site IDs for {len(unique_locations)} unique location(s)...')

        for location in sorted(unique_locations):
            _print_query_inputs('get_siteid_by_name', site_name=location)
            site_id = dnac.get_siteid_by_name(site_name=location)
            site_id_cache[location] = site_id
            if site_id:
                print(f'  Found: {site_id}')
                logging.debug(f'[OK] Resolved Site ID: {location} -> {site_id}')
            else:
                print('  Found: N/A (site_id not found)')
                logging.debug(f'[FAIL] Could not resolve Site ID for location: {location}')

    for ap_row in validated_input_ap_rows:
        existing_floor = str(ap_row.get('Existing Floor', '')).strip()
        new_floor = str(ap_row.get('New Floor', '')).strip()
        runtime_floor = str(ap_row.get('Runtime Floor', '')).strip()
        ap_row['Existing Floor ID'] = site_id_cache.get(existing_floor, '') if existing_floor else ''
        ap_row['New Floor ID'] = site_id_cache.get(new_floor, '') if new_floor else ''
        ap_row['Runtime Floor ID'] = site_id_cache.get(runtime_floor, '') if runtime_floor else ''
        logging.debug(
            'Floor mapping: '
            f'Device Name={ap_row.get("Device Name", "")}, '
            f'Existing Floor={existing_floor}, Existing Floor ID={ap_row.get("Existing Floor ID", "")}, '
            f'New Floor={new_floor}, New Floor ID={ap_row.get("New Floor ID", "")}, '
            f'Runtime Floor={runtime_floor}, Runtime Floor ID={ap_row.get("Runtime Floor ID", "")}'
        )

        if runtime_floor and not ap_row.get('Runtime Floor ID'):
            logging.warning(
                f'Runtime floor ID missing for Device Name={ap_row.get("Device Name", "")}, Runtime Floor={runtime_floor}'
            )

    # Retrieve runtime AP position/radios using runtime floor and hostname
    print('\nRetrieving runtime AP position and radios...')
    logging.debug('Retrieving runtime AP position and radios...')
    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        hostname = str(ap_row.get('Device Name', '')).strip()
        runtime_floor_id = str(ap_row.get('Runtime Floor ID', '')).strip()
        ap_row['Runtime AP Position and Radios'] = {}

        if not hostname or not runtime_floor_id:
            logging.debug(
                f'[{index}/{total_rows}] Skip runtime AP position lookup: '
                f'hostname="{hostname}", floor_id="{runtime_floor_id}"'
            )
            continue

        runtime_ap_position = dnac.get_access_points_positions(floor_id=runtime_floor_id, name=hostname)
        if runtime_ap_position is not None:
            ap_data = (
                runtime_ap_position[0]
                if isinstance(runtime_ap_position, list) and len(runtime_ap_position) > 0
                else runtime_ap_position
            )
            ap_row['Runtime AP Position and Radios'] = ap_data if isinstance(ap_data, dict) else {}
            print(f'[{index}/{total_rows}] ✓ Retrieved runtime AP position/radios for {hostname}')
            logging.debug(f'[{index}/{total_rows}] [OK] Retrieved runtime AP position/radios for {hostname}')
        else:
            print(f'[{index}/{total_rows}] ✗ Could not retrieve runtime AP position/radios for {hostname}')
            logging.debug(f'[{index}/{total_rows}] [FAIL] Could not retrieve runtime AP position/radios for {hostname}')

    runtime_position_found = sum(
        1 for r in validated_input_ap_rows if isinstance(r.get('Runtime AP Position and Radios'), dict) and r.get('Runtime AP Position and Radios')
    )
    logging.info(
        f'Runtime AP position retrieval summary: found={runtime_position_found}, missing={total_rows - runtime_position_found}, total={total_rows}'
    )

    # Build planned AP position payload object per validated row
    print('\nBuilding planned AP position payloads...')
    logging.debug('Building planned AP position payloads...')
    for index, ap_row in enumerate(validated_input_ap_rows, 1):
        radios_payload = []
        for radio_index in range(3):
            band = ap_row.get(f'band{radio_index}', '')
            channel = ap_row.get(f'channel{radio_index}', '')
            tx_power = ap_row.get(f'tx_power{radio_index}', '')
            antenna_name = ap_row.get(f'antenna_name{radio_index}', '')
            antenna_azimuth = ap_row.get(f'antenna_azimuth{radio_index}', '')
            antenna_elevation = ap_row.get(f'antenna_elevation{radio_index}', '')

            has_radio_data = any(
                value not in [None, '']
                for value in [band, channel, tx_power, antenna_name, antenna_azimuth, antenna_elevation]
            )
            if not has_radio_data:
                continue

            radio_payload = {
                'bands': [band] if band not in [None, ''] else [],
                'channel': channel,
                'txPower': tx_power,
                'antenna': {
                    'name': antenna_name,
                    'azimuth': antenna_azimuth,
                    'elevation': antenna_elevation,
                },
            }
            radios_payload.append(radio_payload)
            logging.debug(
                f'[{index}/{total_rows}] Added radio payload index={radio_index} for Device Name={ap_row.get("Device Name", "")}: '
                f'band={band}, channel={channel}, txPower={tx_power}, antennaName={antenna_name}'
            )

        ap_row['Planned AP Position'] = {
            'name': ap_row.get('Device Name', ''),
            'macAddress': ap_row.get('MAC Address', ''),
            'type': ap_row.get('type', ''),
            'position': {
                'x': ap_row.get('New X', ''),
                'y': ap_row.get('New Y', ''),
                'z': ap_row.get('New Z', ''),
            },
            'radios': radios_payload,
        }
        logging.debug(
            f'[{index}/{total_rows}] Planned AP Position created for Device Name={ap_row.get("Device Name", "")}: '
            f'radios_count={len(radios_payload)}, has_mac={bool(ap_row.get("MAC Address"))}'
        )

    # Unassign devices when Existing Floor and New Floor are different
    print('\nUnassigning devices from existing floors where applicable...')
    logging.debug('Unassigning devices from existing floors where applicable...')

    devices_to_unassign = [
        r for r in validated_input_ap_rows
        if str(r.get('Existing Floor', '')).strip()
        and str(r.get('New Floor', '')).strip()
        and str(r.get('Existing Floor', '')).strip() != str(r.get('New Floor', '')).strip()
    ]

    if devices_to_unassign:
        print(f'\nFound {len(devices_to_unassign)} device(s) requiring unassign from existing floor')
        logging.debug(f'Found {len(devices_to_unassign)} device(s) requiring unassign from existing floor')

        for i, device_row in enumerate(devices_to_unassign, 1):
            device_uuid = str(device_row.get('Device UUID', '')).strip()
            device_name = str(device_row.get('Device Name', 'Unknown')).strip()
            existing_floor = str(device_row.get('Existing Floor', '')).strip()
            new_floor = str(device_row.get('New Floor', '')).strip()

            print(f'\n[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
            logging.debug(f'[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
            print(f'  Existing Floor: {existing_floor}')
            logging.debug(f'  Existing Floor: {existing_floor}')
            print(f'  New Floor: {new_floor}')
            logging.debug(f'  New Floor: {new_floor}')
            print(f'  Device UUID: {device_uuid}')
            logging.debug(f'  Device UUID: {device_uuid}')

            # Use runtime location captured from the earlier get_device_detail stage.
            runtime_location_from_initial_lookup = str(device_row.get('Runtime Floor', '')).strip()

            if not device_uuid:
                print('  ✗ Skipped - missing Device UUID')
                logging.debug('  [FAIL] Skipped - missing Device UUID')
                device_row['Unassign Status'] = 'Skipped: Missing Device UUID'
                device_row['Unassign Task ID'] = 'N/A'
                continue

            unassign_result = dnac.unassign_device_from_site(device_ids=[device_uuid])

            if unassign_result and 'taskId' in unassign_result:
                task_id = unassign_result['taskId']
                print(f'  ✓ Unassign task created: {task_id}')
                logging.debug(f'  [OK] Unassign task created: {task_id}')
                print('  → Monitoring task status...')
                logging.debug('  -> Monitoring task status...')

                max_wait = 120
                poll_interval = 5
                start_time = time.time()

                while time.time() - start_time < max_wait:
                    task_info = dnac.get_tasks_by_id(task_id)

                    if task_info:
                        task_status = task_info.get('status', '').upper()

                        if task_status == 'SUCCESS':
                            print('  ✓ Unassign completed successfully')
                            logging.debug('  [OK] Unassign completed successfully')
                            device_row['Unassign Status'] = 'Success'
                            device_row['Unassign Task ID'] = task_id

                            if runtime_location_from_initial_lookup != existing_floor:
                                runtime_location_display = (
                                    runtime_location_from_initial_lookup
                                    if runtime_location_from_initial_lookup else '(empty)'
                                )
                                print(
                                    f'  ! Note: Unassign task succeeded, but runtime-location is '
                                    f'{runtime_location_display}, which is different from Existing Floor '
                                    f'{existing_floor} in input file.'
                                )
                                logging.debug(
                                    f'Unassign succeeded but runtime location differs for {device_name}: '
                                    f'runtime_location={runtime_location_display}, existing_floor={existing_floor}'
                                )
                            break
                        if task_status == 'FAILURE':
                            # Query detailed task info to get richer failure context when available
                            task_detail = dnac.get_task_detail_by_id(task_id)
                            detail_parts = []
                            if isinstance(task_detail, dict):
                                failure_reason = task_detail.get('failureReason')
                                progress = task_detail.get('progress')
                                error_code = task_detail.get('errorCode')
                                data = task_detail.get('data')

                                if failure_reason:
                                    detail_parts.append(f'failureReason={failure_reason}')
                                if progress:
                                    detail_parts.append(f'progress={progress}')
                                if error_code:
                                    detail_parts.append(f'errorCode={error_code}')
                                if data:
                                    detail_parts.append(f'data={data}')

                            if detail_parts:
                                error_msg = '; '.join(detail_parts)
                            else:
                                error_msg = task_info.get('failureReason', 'Unknown error')

                            print(f'  ✗ Unassign failed: {error_msg}')
                            logging.debug(f'  [FAIL] Unassign failed: {error_msg}')
                            device_row['Unassign Status'] = f'Failed: {error_msg}'
                            device_row['Unassign Task ID'] = task_id

                            if runtime_location_from_initial_lookup == '':
                                print(
                                    '  ! Note: Unassign task failed, but device is currently unassigned '
                                    '(runtime-location is empty).'
                                )
                                logging.debug(
                                    f'Unassign task failed but runtime location is empty for {device_name}'
                                )
                            break

                        print(f'  → Task status: {task_status}')
                        logging.debug(f'  -> Task status: {task_status}')
                        time.sleep(poll_interval)
                    else:
                        print('  ! Warning: Could not retrieve task status')
                        logging.debug('  ! Warning: Could not retrieve task status')
                        time.sleep(poll_interval)

                if time.time() - start_time >= max_wait:
                    print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                    logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                    device_row['Unassign Status'] = 'Timeout'
                    device_row['Unassign Task ID'] = task_id
            else:
                print('  ✗ Failed to create unassign task')
                logging.debug('  [FAIL] Failed to create unassign task')
                device_row['Unassign Status'] = 'Failed to create task'
                device_row['Unassign Task ID'] = 'N/A'
    else:
        print('\nNo devices require unassign (Existing Floor == New Floor or missing floor values)')
        logging.debug('No devices require unassign (Existing Floor == New Floor or missing floor values)')

    # Wait 1 minute before continuing to the next stage
    wait_seconds = 60
    print('\nWaiting 1 minute before continuing...')
    logging.debug('Waiting 1 minute before continuing...')
    for remaining in range(wait_seconds, 0, -1):
        mins, secs = divmod(remaining, 60)
        print(
            f'\rContinuing in {mins:02d}:{secs:02d} ...',
            end='',
            flush=True
        )
        time.sleep(1)
    print('\rContinuing in 00:00 ... done.                                ')
    logging.debug('1-minute wait completed, continuing to next stage.')

    # Poll device details until unassigned devices show blank location
    print('\nVerifying unassigned devices until location becomes empty...')
    logging.debug('Verifying unassigned devices until location becomes empty...')

    for device_row in devices_to_unassign:
        device_row['Unassign Location Clear Status'] = device_row.get('Unassign Location Clear Status', '')
        device_row['Post-Unassign Location'] = device_row.get('Post-Unassign Location', '')

    location_verify_rows = [
        r for r in devices_to_unassign
        if str(r.get('Unassign Status', '')).strip().upper() == 'SUCCESS'
    ]

    for device_row in devices_to_unassign:
        if device_row not in location_verify_rows:
            if not device_row.get('Unassign Location Clear Status'):
                device_row['Unassign Location Clear Status'] = 'Skipped: Unassign not successful'

    if location_verify_rows:
        total_verify_devices = len(location_verify_rows)
        cleared_device_indexes = set()
        poll_round = 0
        # Tuning options for post-unassign location verification polling
        poll_interval_seconds = 60
        max_poll_rounds = 20  # Set to None for unlimited polling

        print(f'Checking {total_verify_devices} unassigned device(s) for empty location...')
        logging.debug(f'Checking {total_verify_devices} unassigned device(s) for empty location...')

        while len(cleared_device_indexes) < total_verify_devices:
            if max_poll_rounds is not None and poll_round >= max_poll_rounds:
                print(f'  ! Reached max poll rounds ({max_poll_rounds}) before all devices were cleared')
                logging.debug(
                    f'Reached max poll rounds ({max_poll_rounds}) before all devices were cleared'
                )
                for verify_index, device_row in enumerate(location_verify_rows):
                    if verify_index not in cleared_device_indexes:
                        current_status = str(device_row.get('Unassign Location Clear Status', '')).strip()
                        if not current_status or current_status.startswith('Pending'):
                            device_row['Unassign Location Clear Status'] = 'Max poll reached'
                break

            poll_round += 1
            logging.debug(f'Unassign location verification round {poll_round}')

            for verify_index, device_row in enumerate(location_verify_rows):
                if verify_index in cleared_device_indexes:
                    continue

                device_name = str(device_row.get('Device Name', '')).strip()
                floor_id = str(device_row.get('Existing Floor ID', '')).strip()

                if not device_name:
                    device_row['Unassign Location Clear Status'] = 'Skipped: Missing Device Name'
                    cleared_device_indexes.add(verify_index)
                    continue

                device_detail = dnac.get_device_detail(identifier='nwDeviceName', searchBy=device_name)
                if not isinstance(device_detail, dict):
                    logging.debug(
                        f'Pending location clear for Device Name={device_name}, floor_id={floor_id}: '
                        'get_device_detail returned no payload'
                    )
                    continue

                current_location = str(device_detail.get('location', '')).strip()
                device_row['Post-Unassign Location'] = current_location

                if current_location == '':
                    device_row['Unassign Location Clear Status'] = 'Cleared'
                    cleared_device_indexes.add(verify_index)
                    logging.debug(
                        f'Location cleared for Device Name={device_name}, floor_id={floor_id} (round={poll_round})'
                    )
                else:
                    device_row['Unassign Location Clear Status'] = f'Pending: {current_location}'

            cleared_count = len(cleared_device_indexes)
            cleared_percent = (cleared_count / total_verify_devices) * 100
            print(
                f'\r  Location cleared: {cleared_count}/{total_verify_devices} '
                f'({cleared_percent:.2f}%)                     ',
                end='',
                flush=True
            )
            logging.debug(
                f'Unassign location verification progress: {cleared_count}/{total_verify_devices} '
                f'({cleared_percent:.2f}%)'
            )

            if cleared_count >= total_verify_devices:
                print('\n  ✓ All unassigned devices have empty location')
                logging.debug('All unassigned devices have empty location')
                break

            for remaining_seconds in range(poll_interval_seconds, 0, -1):
                minutes, seconds = divmod(remaining_seconds, 60)
                print(
                    f'\r  Next verification poll in {minutes:02d}:{seconds:02d} ...',
                    end='',
                    flush=True
                )
                time.sleep(1)
            print(
                '\r  Next verification poll in 00:00 ... running.                 ',
                end='',
                flush=True
            )
    else:
        print('No successfully unassigned devices to verify location clear state.')
        logging.debug('No successfully unassigned devices to verify location clear state.')

    # Cleanup planned APs on floors with unassigned devices before adding new planned APs
    print('\nCleaning up existing planned APs for floors with unassigned devices...')
    logging.debug('Cleaning up existing planned APs for floors with unassigned devices...')

    delete_source_rows = location_verify_rows if location_verify_rows else []
    floor_unassigned_ap_map = {}
    for device_row in delete_source_rows:
        floor_id = str(device_row.get('Existing Floor ID', '')).strip()
        device_name = str(device_row.get('Device Name', '')).strip()
        if not floor_id or not device_name:
            continue
        floor_unassigned_ap_map.setdefault(floor_id, set()).add(device_name)

    if floor_unassigned_ap_map:
        for floor_id, unassigned_ap_names in floor_unassigned_ap_map.items():
            print(f'\nFloor ID: {floor_id} | Checking planned AP matches for {len(unassigned_ap_names)} AP(s)')
            logging.debug(
                f'Checking planned AP matches for floor_id={floor_id}, '
                f'unassigned_ap_count={len(unassigned_ap_names)}'
            )

            planned_ap_data = dnac.get_planned_access_points_for_floor(floor_id)
            if not isinstance(planned_ap_data, list):
                print('  ! Planned AP list unavailable; skipping floor cleanup')
                logging.debug(f'Planned AP list unavailable for floor_id={floor_id}; skipping cleanup')
                continue

            floor_match_count = 0
            for item in planned_ap_data:
                if not isinstance(item, dict):
                    continue

                attributes = item.get('attributes', {}) if isinstance(item.get('attributes'), dict) else {}
                planned_ap_name = str(item.get('name') or attributes.get('name') or '').strip()
                planned_ap_id = str(
                    attributes.get('instanceUuid')
                    or item.get('instanceUuid')
                    or ''
                ).strip()

                if not planned_ap_name or planned_ap_name not in unassigned_ap_names:
                    continue

                floor_match_count += 1
                if not planned_ap_id:
                    print(f'  ! Match found but missing planned AP UUID for name={planned_ap_name}')
                    logging.debug(
                        f'Match found but missing planned AP UUID for floor_id={floor_id}, name={planned_ap_name}'
                    )
                    continue

                delete_task_id = dnac.delete_planned_access_point_for_floor(
                    floor_id=floor_id,
                    planned_access_point_uuid=planned_ap_id
                )

                if delete_task_id:
                    print(
                        f'  ✓ Delete planned AP task created: name={planned_ap_name}, '
                        f'planned_ap_id={planned_ap_id}, delete_task_id={delete_task_id}'
                    )
                    logging.debug(
                        f'Delete planned AP task created for floor_id={floor_id}, name={planned_ap_name}, '
                        f'planned_ap_id={planned_ap_id}, delete_task_id={delete_task_id}'
                    )

                    max_wait = 120
                    poll_interval = 5
                    start_time = time.time()

                    while time.time() - start_time < max_wait:
                        task_info = dnac.get_tasks_by_id(delete_task_id)

                        if task_info:
                            task_status = str(task_info.get('status', '')).upper()

                            if task_status == 'SUCCESS':
                                print(f'  ✓ Delete planned AP completed successfully for {planned_ap_name}')
                                logging.debug(
                                    f'Delete planned AP completed successfully for floor_id={floor_id}, '
                                    f'name={planned_ap_name}, delete_task_id={delete_task_id}'
                                )
                                break

                            if task_status == 'FAILURE':
                                task_detail = dnac.get_task_detail_by_id(delete_task_id)
                                detail_parts = []
                                if isinstance(task_detail, dict):
                                    failure_reason = task_detail.get('failureReason')
                                    progress = task_detail.get('progress')
                                    error_code = task_detail.get('errorCode')
                                    data = task_detail.get('data')

                                    if failure_reason:
                                        detail_parts.append(f'failureReason={failure_reason}')
                                    if progress:
                                        detail_parts.append(f'progress={progress}')
                                    if error_code:
                                        detail_parts.append(f'errorCode={error_code}')
                                    if data:
                                        detail_parts.append(f'data={data}')

                                if detail_parts:
                                    error_msg = '; '.join(detail_parts)
                                else:
                                    error_msg = task_info.get('failureReason', 'Unknown error')

                                print(f'  ✗ Delete planned AP failed for {planned_ap_name}: {error_msg}')
                                logging.debug(
                                    f'Delete planned AP failed for floor_id={floor_id}, '
                                    f'name={planned_ap_name}, delete_task_id={delete_task_id}, '
                                    f'error={error_msg}'
                                )
                                break

                            print(f'  → Delete task status ({planned_ap_name}): {task_status}')
                            logging.debug(
                                f'Delete task status for floor_id={floor_id}, '
                                f'name={planned_ap_name}, delete_task_id={delete_task_id}, status={task_status}'
                            )
                            time.sleep(poll_interval)
                        else:
                            print('  ! Warning: Could not retrieve delete task status')
                            logging.debug(
                                f'Could not retrieve delete task status for floor_id={floor_id}, '
                                f'name={planned_ap_name}, delete_task_id={delete_task_id}'
                            )
                            time.sleep(poll_interval)

                    if time.time() - start_time >= max_wait:
                        print(f'  ! Timeout: Delete task did not complete within {max_wait} seconds')
                        logging.debug(
                            f'Delete task timeout for floor_id={floor_id}, '
                            f'name={planned_ap_name}, delete_task_id={delete_task_id}'
                        )
                else:
                    print(
                        f'  ! Delete requested for planned AP name={planned_ap_name}, '
                        f'planned_ap_id={planned_ap_id} (no task id returned)'
                    )
                    logging.debug(
                        f'Delete requested with no task id for floor_id={floor_id}, '
                        f'name={planned_ap_name}, planned_ap_id={planned_ap_id}'
                    )

            if floor_match_count == 0:
                print('  No matched planned AP found on this floor; continuing.')
                logging.debug(f'No matched planned AP found for floor_id={floor_id}')
    else:
        print('No unassigned device floors found for planned AP cleanup; continuing.')
        logging.debug('No unassigned device floors found for planned AP cleanup; continuing.')

    # Add planned AP positions by New Floor ID in batches (max 100 per API call)
    print('\nAdding planned AP positions to new floors...')
    logging.debug('Adding planned AP positions to new floors...')

    floor_payload_map = {}
    floor_row_map = {}

    for ap_row in validated_input_ap_rows:
        new_floor_id = str(ap_row.get('New Floor ID', '')).strip()
        planned_ap_position = ap_row.get('Planned AP Position')
        device_name = str(ap_row.get('Device Name', 'Unknown')).strip()

        # Default status values for traceability
        ap_row['Planned AP Add Status'] = ap_row.get('Planned AP Add Status', '')
        ap_row['Planned AP Add Task ID'] = ap_row.get('Planned AP Add Task ID', '')

        if not new_floor_id:
            ap_row['Planned AP Add Status'] = 'Skipped: Missing New Floor ID'
            ap_row['Planned AP Add Task ID'] = 'N/A'
            logging.debug(f'Skip planned AP add for {device_name}: missing New Floor ID')
            continue

        if not isinstance(planned_ap_position, dict) or not planned_ap_position:
            ap_row['Planned AP Add Status'] = 'Skipped: Missing Planned AP Position'
            ap_row['Planned AP Add Task ID'] = 'N/A'
            logging.debug(f'Skip planned AP add for {device_name}: missing Planned AP Position')
            continue

        floor_payload_map.setdefault(new_floor_id, []).append(planned_ap_position)
        floor_row_map.setdefault(new_floor_id, []).append(ap_row)

    if floor_payload_map:
        print(f'\nPrepared planned AP payloads for {len(floor_payload_map)} floor(s).')
        logging.debug(f'Prepared planned AP payloads for {len(floor_payload_map)} floor(s).')

        for floor_id, floor_payloads in floor_payload_map.items():
            floor_rows = floor_row_map.get(floor_id, [])
            row_by_name = {
                str(row.get('Device Name', '')).strip(): row
                for row in floor_rows
            }

            print('\n' + '-' * 80)
            print(f'Floor ID: {floor_id}')
            print(f'Total AP payloads: {len(floor_payloads)}')
            logging.debug(f'Floor ID: {floor_id}, Total AP payloads: {len(floor_payloads)}')

            batch_size = 100
            for batch_start in range(0, len(floor_payloads), batch_size):
                batch_payload = floor_payloads[batch_start:batch_start + batch_size]
                batch_number = (batch_start // batch_size) + 1

                print(f'\nBatch {batch_number}: Adding {len(batch_payload)} planned AP position(s)...')
                logging.debug(
                    f'Batch {batch_number}: Adding {len(batch_payload)} planned AP position(s) for floor {floor_id}'
                )

                add_task_id = dnac.add_planned_access_points_positions(
                    floor_id=floor_id,
                    positions_data=batch_payload
                )

                batch_names = [str(item.get('name', '')).strip() for item in batch_payload]

                if not add_task_id:
                    print('  ✗ Failed to create add planned AP task')
                    logging.debug('  [FAIL] Failed to create add planned AP task')
                    for name in batch_names:
                        if name in row_by_name:
                            row_by_name[name]['Planned AP Add Status'] = 'Failed to create task'
                            row_by_name[name]['Planned AP Add Task ID'] = 'N/A'
                    continue

                print(f'  ✓ Add planned AP task created: {add_task_id}')
                logging.debug(f'  [OK] Add planned AP task created: {add_task_id}')
                for name in batch_names:
                    if name in row_by_name:
                        row_by_name[name]['Planned AP Add Task ID'] = add_task_id

                max_wait = 120
                poll_interval = 5
                start_time = time.time()
                batch_final_status = ''
                batch_error_msg = ''

                while time.time() - start_time < max_wait:
                    task_info = dnac.get_tasks_by_id(add_task_id)

                    if task_info:
                        task_status = str(task_info.get('status', '')).upper()

                        if task_status == 'SUCCESS':
                            batch_final_status = 'Success'
                            print('\r  ✓ Add planned AP completed successfully                      ')
                            logging.debug('  [OK] Add planned AP completed successfully')
                            break

                        if task_status == 'FAILURE':
                            # Get detailed task failure information when available
                            task_detail = dnac.get_task_detail_by_id(add_task_id)
                            detail_parts = []
                            if isinstance(task_detail, dict):
                                failure_reason = task_detail.get('failureReason')
                                progress = task_detail.get('progress')
                                error_code = task_detail.get('errorCode')
                                data = task_detail.get('data')

                                if failure_reason:
                                    detail_parts.append(f'failureReason={failure_reason}')
                                if progress:
                                    detail_parts.append(f'progress={progress}')
                                if error_code:
                                    detail_parts.append(f'errorCode={error_code}')
                                if data:
                                    detail_parts.append(f'data={data}')

                            if detail_parts:
                                batch_error_msg = '; '.join(detail_parts)
                            else:
                                batch_error_msg = task_info.get('failureReason', 'Unknown error')

                            batch_final_status = f'Failed: {batch_error_msg}'
                            print(f'\r  ✗ Add planned AP failed: {batch_error_msg}                      ')
                            logging.debug(f'  [FAIL] Add planned AP failed: {batch_error_msg}')
                            break

                        print(
                            f'\r  → Add planned AP task status: {task_status}                      ',
                            end='',
                            flush=True
                        )
                        logging.debug(f'  -> Task status: {task_status}')
                        time.sleep(poll_interval)
                    else:
                        print(
                            '\r  ! Warning: Could not retrieve task status                      ',
                            end='',
                            flush=True
                        )
                        logging.debug('  ! Warning: Could not retrieve task status')
                        time.sleep(poll_interval)

                if not batch_final_status:
                    batch_final_status = 'Timeout'
                    print(f'\r  ! Timeout: Task did not complete within {max_wait} seconds                      ')
                    logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')

                for name in batch_names:
                    if name in row_by_name:
                        row_by_name[name]['Planned AP Add Status'] = batch_final_status

    else:
        print('\nNo planned AP payloads available to submit.')
        logging.debug('No planned AP payloads available to submit.')

    planned_ap_add_success_rows = [
        row for row in validated_input_ap_rows
        if str(row.get('Planned AP Add Status', '')).strip().upper().startswith('SUCCESS')
    ]

    if not planned_ap_add_success_rows:
        print('\nNo successful planned AP add task found. Exiting workflow.')
        logging.debug('No successful planned AP add task found. Exiting workflow.')
        logging.debug(json.dumps(validated_input_ap_rows, indent=2))
        return True

    # Wait 1 minute to allow backend consistency before fetching planned AP data
    wait_seconds = 60
    print('\nWaiting 1 minute before fetching planned AP and AP data for data consistency...')
    logging.debug('Waiting 1 minute before fetching planned AP and AP data for data consistency...')
    for remaining_seconds in range(wait_seconds, 0, -1):
        minutes, seconds = divmod(remaining_seconds, 60)
        print(
            f'\rContinuing in {minutes:02d}:{seconds:02d} ...',
            end='',
            flush=True
        )
        time.sleep(1)
    print('\rContinuing in 00:00 ... done.                                ')
    logging.debug('1-minute consistency wait completed, continuing planned AP fetch stage.')

    # Monitor planned AP visibility until newly added Planned APs appear in system response
    print('\nMonitoring AP visibility in system...')
    logging.debug('Monitoring AP visibility in system...')

    for ap_row in validated_input_ap_rows:
        ap_row['Planned AP Visible Status'] = ap_row.get('Planned AP Visible Status', '')
        ap_row['AP Position Visible Status'] = ap_row.get('AP Position Visible Status', '')
        ap_row['Skip Site Assign'] = ap_row.get('Skip Site Assign', 'No')

    planned_ap_visibility_rows = [
        r for r in validated_input_ap_rows
        if str(r.get('Planned AP Add Status', '')).strip().upper() == 'SUCCESS'
        and str(r.get('New Floor ID', '')).strip()
        and str(r.get('Device Name', '')).strip()
    ]

    for ap_row in validated_input_ap_rows:
        if ap_row not in planned_ap_visibility_rows and not ap_row.get('Planned AP Visible Status'):
            ap_row['Planned AP Visible Status'] = 'Skipped: Planned AP add not successful'

    if planned_ap_visibility_rows:
        # Tuning options for planned AP visibility polling
        visibility_poll_interval_seconds = 10
        visibility_max_poll_rounds = 30  # Set to None for unlimited polling

        total_visibility_targets = len(planned_ap_visibility_rows)
        visible_indexes = set()
        visibility_poll_round = 0

        print(f'Checking {total_visibility_targets} AP(s) for system visibility...')
        logging.debug(f'Checking {total_visibility_targets} AP(s) for system visibility...')

        while len(visible_indexes) < total_visibility_targets:
            if (
                visibility_max_poll_rounds is not None
                and visibility_poll_round >= visibility_max_poll_rounds
            ):
                print(
                    f'\n  ! Reached max visibility poll rounds ({visibility_max_poll_rounds}) '
                    'before all APs appeared'
                )
                logging.debug(
                    f'Reached max visibility poll rounds ({visibility_max_poll_rounds}) '
                    'before all APs appeared'
                )
                for row_index, ap_row in enumerate(planned_ap_visibility_rows):
                    if row_index not in visible_indexes:
                        current_status = str(ap_row.get('Planned AP Visible Status', '')).strip()
                        if not current_status or current_status.startswith('Pending'):
                            ap_row['Planned AP Visible Status'] = 'Max poll reached'
                break

            visibility_poll_round += 1
            logging.debug(f'AP visibility poll round {visibility_poll_round}')

            for row_index, ap_row in enumerate(planned_ap_visibility_rows):
                if row_index in visible_indexes:
                    continue

                floor_id = str(ap_row.get('New Floor ID', '')).strip()
                ap_name = str(ap_row.get('Device Name', '')).strip()

                planned_api_output = dnac.get_planned_ap_position(floor_id=floor_id, name=ap_name)
                if not isinstance(planned_api_output, list):
                    ap_row['Planned AP Visible Status'] = 'Pending: API response unavailable'
                    planned_api_output = []

                ap_position_output = dnac.get_access_points_positions(floor_id=floor_id, name=ap_name)
                if ap_position_output is None:
                    ap_row['AP Position Visible Status'] = 'Pending: API response unavailable'
                    ap_position_output = []
                elif isinstance(ap_position_output, dict):
                    ap_position_output = [ap_position_output]
                elif not isinstance(ap_position_output, list):
                    ap_position_output = []

                matched_item = None
                for candidate in planned_api_output:
                    if not isinstance(candidate, dict):
                        continue
                    if str(candidate.get('name', '')).strip() == ap_name:
                        matched_item = candidate
                        break

                matched_ap_position_item = None
                for candidate in ap_position_output:
                    if not isinstance(candidate, dict):
                        continue
                    if str(candidate.get('name', '')).strip() == ap_name:
                        matched_ap_position_item = candidate
                        break

                is_planned_visible = matched_item is not None
                is_ap_position_visible = matched_ap_position_item is not None

                if is_ap_position_visible:
                    ap_row['AP Position Visible Status'] = 'Visible'
                    ap_row['Skip Site Assign'] = 'Yes'
                    ap_row['Assign Status'] = 'Success: Already visible in AP position after planned AP add'
                    ap_row['Assign Task ID'] = 'N/A'
                else:
                    ap_row['AP Position Visible Status'] = 'Pending: Not visible yet'

                if is_planned_visible:
                    ap_row['Planned AP Visible Status'] = 'Visible'
                elif is_ap_position_visible:
                    ap_row['Planned AP Visible Status'] = 'Visible (via AP position)'
                else:
                    ap_row['Planned AP Visible Status'] = 'Pending: Not visible yet'

                if is_planned_visible or is_ap_position_visible:
                    visible_indexes.add(row_index)
                    logging.debug(
                        f'Visibility satisfied for Device Name={ap_name}, floor_id={floor_id}, '
                        f'round={visibility_poll_round}, '
                        f'planned_visible={is_planned_visible}, ap_position_visible={is_ap_position_visible}'
                    )

            visible_count = len(visible_indexes)
            visible_percent = (visible_count / total_visibility_targets) * 100
            planned_api_visible_count = sum(
                1
                for row in planned_ap_visibility_rows
                if str(row.get('Planned AP Visible Status', '')).strip().upper() == 'VISIBLE'
            )
            ap_position_visible_count = sum(
                1
                for row in planned_ap_visibility_rows
                if str(row.get('AP Position Visible Status', '')).strip().upper() == 'VISIBLE'
            )
            print(
                f'\r  Visibility progress: total={visible_count}/{total_visibility_targets} '
                f'({visible_percent:.2f}%) | planned_api={planned_api_visible_count} '
                f'| ap_position_api={ap_position_visible_count}                    ',
                end='',
                flush=True
            )
            logging.debug(
                'AP visibility progress (Step: Adding Planned AP): '
                f'total={visible_count}/{total_visibility_targets} ({visible_percent:.2f}%), '
                f'planned_api={planned_api_visible_count}, ap_position_api={ap_position_visible_count}'
            )

            if visible_count >= total_visibility_targets:
                print(
                    '\n  ✓ All AP targets are visible in system response '
                    f'(planned_api={planned_api_visible_count}, ap_position_api={ap_position_visible_count}, '
                    f'total={visible_count}/{total_visibility_targets})'
                )
                logging.debug(
                    'All AP targets are visible in system response '
                    f'(planned_api={planned_api_visible_count}, ap_position_api={ap_position_visible_count}, '
                    f'total={visible_count}/{total_visibility_targets})'
                )
                break

            for remaining_seconds in range(visibility_poll_interval_seconds, 0, -1):
                minutes, seconds = divmod(remaining_seconds, 60)
                print(
                    f'\r  Next visibility poll in {minutes:02d}:{seconds:02d} ...',
                    end='',
                    flush=True
                )
                time.sleep(1)
            print(
                '\r  Next visibility poll in 00:00 ... running.                  ',
                end='',
                flush=True
            )
    else:
        print('No successful planned AP add rows to verify visibility.')
        logging.debug('No successful planned AP add rows to verify visibility.')

    # Fetch planned AP data per floor and map instanceUuid to each row as planned_ap_id
    print('\nFetching planned AP data to map planned_ap_id...')
    logging.debug('Fetching planned AP data to map planned_ap_id...')

    for ap_row in validated_input_ap_rows:
        ap_row['planned_ap_id'] = ap_row.get('planned_ap_id', '')

    if floor_payload_map:
        for floor_id, floor_rows in floor_row_map.items():
            planned_ap_data = dnac.get_planned_access_points_for_floor(floor_id)

            if not isinstance(planned_ap_data, list):
                print(f'  ! No planned AP list returned for floor_id={floor_id}')
                logging.debug(f'No planned AP list returned for floor_id={floor_id}')
                continue

            planned_ap_map = {}
            for item in planned_ap_data:
                if not isinstance(item, dict):
                    continue

                attributes = item.get('attributes', {}) if isinstance(item.get('attributes'), dict) else {}

                item_name = item.get('name') or attributes.get('name') or ''
                item_instance_uuid = (
                    item.get('instanceUuid')
                    or attributes.get('instanceUuid')
                    or ''
                )

                item_name = str(item_name).strip()
                item_instance_uuid = str(item_instance_uuid).strip()

                if item_name and item_instance_uuid:
                    planned_ap_map[item_name] = item_instance_uuid

            for row in floor_rows:
                device_name = str(row.get('Device Name', '')).strip()
                if device_name in planned_ap_map:
                    row['planned_ap_id'] = planned_ap_map[device_name]
                    print(f'  ✓ Mapped planned_ap_id for Device Name={device_name}, floor_id={floor_id}, planned_ap_id={row["planned_ap_id"]}')
                    logging.debug(
                        f'Mapped planned_ap_id for Device Name={device_name}, '
                        f'floor_id={floor_id}, planned_ap_id={row["planned_ap_id"]}'
                    )
                else:
                    print(f'  ! No planned_ap_id found for Device Name={device_name}, floor_id={floor_id}')
                    logging.debug(
                        f'No planned_ap_id found for Device Name={device_name}, floor_id={floor_id}'
                    )
    else:
        print('\nSkip planned_ap_id mapping because no floor payloads were prepared.')
        logging.debug('Skip planned_ap_id mapping because no floor payloads were prepared.')


    # Step 21/22 disabled and moved to end-of-file as comments for reference.
    # (Planned AP position compare loop)

    # Assign AP devices to site using New Floor ID and Device UUID
    print('\nAssigning AP devices to sites...')
    logging.debug('Assigning AP devices to sites...')

    site_assign_row_map = {}
    for ap_row in validated_input_ap_rows:
        ap_row['Assign Status'] = ap_row.get('Assign Status', '')
        ap_row['Assign Task ID'] = ap_row.get('Assign Task ID', '')

        if str(ap_row.get('Skip Site Assign', 'No')).strip().upper() == 'YES':
            if not ap_row['Assign Status']:
                ap_row['Assign Status'] = 'Skipped: Already assigned after planned AP add'
            if not ap_row['Assign Task ID']:
                ap_row['Assign Task ID'] = 'N/A'
            continue

        site_id = str(ap_row.get('New Floor ID', '')).strip()
        device_uuid = str(ap_row.get('Device UUID', '')).strip()

        if not site_id:
            ap_row['Assign Status'] = 'Skipped: Missing New Floor ID'
            ap_row['Assign Task ID'] = 'N/A'
            continue

        if not device_uuid:
            ap_row['Assign Status'] = 'Skipped: Missing Device UUID'
            ap_row['Assign Task ID'] = 'N/A'
            continue

        site_assign_row_map.setdefault(site_id, []).append(ap_row)

    if site_assign_row_map:
        print(f'\nPrepared AP site-assign payloads for {len(site_assign_row_map)} site(s).')
        logging.debug(f'Prepared AP site-assign payloads for {len(site_assign_row_map)} site(s).')

        for site_id, site_rows in site_assign_row_map.items():
            print('\n' + '-' * 80)
            print(f'Site ID (New Floor ID): {site_id}')
            print(f'Total AP rows: {len(site_rows)}')
            logging.debug(f'Site ID (New Floor ID): {site_id}, Total AP rows: {len(site_rows)}')

            batch_size = 100
            for batch_start in range(0, len(site_rows), batch_size):
                batch_rows = site_rows[batch_start:batch_start + batch_size]
                batch_number = (batch_start // batch_size) + 1

                batch_device_ids = []
                seen_device_ids = set()
                for row in batch_rows:
                    device_id = str(row.get('Device UUID', '')).strip()
                    if device_id and device_id not in seen_device_ids:
                        batch_device_ids.append(device_id)
                        seen_device_ids.add(device_id)

                if not batch_device_ids:
                    for row in batch_rows:
                        row['Assign Status'] = 'Skipped: Empty device_ids batch'
                        row['Assign Task ID'] = 'N/A'
                    continue

                print(f'\nBatch {batch_number}: Assigning {len(batch_device_ids)} AP device(s) to site...')
                logging.debug(
                    f'Batch {batch_number}: Assigning {len(batch_device_ids)} AP device(s) to site {site_id}'
                )

                assign_result = dnac.assign_devices_to_site(
                    site_id=site_id,
                    device_ids=batch_device_ids
                )

                assign_task_id = (
                    assign_result.get('taskId')
                    if isinstance(assign_result, dict)
                    else None
                )

                if not assign_task_id:
                    print('  ✗ Failed to create site assign task')
                    logging.debug('  [FAIL] Failed to create site assign task')
                    for row in batch_rows:
                        row['Assign Status'] = 'Failed to create task'
                        row['Assign Task ID'] = 'N/A'
                    continue

                print(f'  ✓ Site assign task created: {assign_task_id}')
                logging.debug(f'  [OK] Site assign task created: {assign_task_id}')
                for row in batch_rows:
                    row['Assign Task ID'] = assign_task_id

                max_wait = 120
                poll_interval = 5
                start_time = time.time()
                batch_final_status = ''

                while time.time() - start_time < max_wait:
                    task_info = dnac.get_tasks_by_id(assign_task_id)

                    if task_info:
                        task_status = str(task_info.get('status', '')).upper()

                        if task_status == 'SUCCESS':
                            batch_final_status = 'Success'
                            print('  ✓ Site assign completed successfully')
                            logging.debug('  [OK] Site assign completed successfully')
                            break

                        if task_status == 'FAILURE':
                            task_detail = dnac.get_task_detail_by_id(assign_task_id)
                            detail_parts = []
                            if isinstance(task_detail, dict):
                                failure_reason = task_detail.get('failureReason')
                                progress = task_detail.get('progress')
                                error_code = task_detail.get('errorCode')
                                data = task_detail.get('data')

                                if failure_reason:
                                    detail_parts.append(f'failureReason={failure_reason}')
                                if progress:
                                    detail_parts.append(f'progress={progress}')
                                if error_code:
                                    detail_parts.append(f'errorCode={error_code}')
                                if data:
                                    detail_parts.append(f'data={data}')

                            if detail_parts:
                                error_msg = '; '.join(detail_parts)
                            else:
                                error_msg = task_info.get('failureReason', 'Unknown error')

                            batch_final_status = f'Failed: {error_msg}'
                            print(f'  ✗ Site assign failed: {error_msg}')
                            logging.debug(f'  [FAIL] Site assign failed: {error_msg}')
                            break

                        print(f'  → Task status: {task_status}')
                        logging.debug(f'  -> Task status: {task_status}')
                        time.sleep(poll_interval)
                    else:
                        print('  ! Warning: Could not retrieve task status')
                        logging.debug('  ! Warning: Could not retrieve task status')
                        time.sleep(poll_interval)

                if not batch_final_status:
                    batch_final_status = 'Timeout'
                    print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                    logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')

                for row in batch_rows:
                    row['Assign Status'] = batch_final_status
    else:
        print('No valid AP rows available for site assignment.')
        logging.debug('No valid AP rows available for site assignment.')

    # Final verification: confirm device moved to new floor and AP position matches new X/Y/Z
    print('\nFinal verification: checking device location and AP coordinates...')
    logging.debug('Final verification: checking device location and AP coordinates...')

    for ap_row in validated_input_ap_rows:
        ap_row['Post Assign Location Verify Status'] = ap_row.get('Post Assign Location Verify Status', '')
        ap_row['Post Assign Position Verify Status'] = ap_row.get('Post Assign Position Verify Status', '')
        ap_row['Post Assign Verify Status'] = ap_row.get('Post Assign Verify Status', '')
        ap_row['Post Assign Actual Location'] = ap_row.get('Post Assign Actual Location', '')
        ap_row['Post Assign Actual X'] = ap_row.get('Post Assign Actual X', '')
        ap_row['Post Assign Actual Y'] = ap_row.get('Post Assign Actual Y', '')
        ap_row['Post Assign Actual Z'] = ap_row.get('Post Assign Actual Z', '')

    post_assign_verify_rows = []
    for ap_row in validated_input_ap_rows:
        assign_status = str(ap_row.get('Assign Status', '')).strip().upper()
        skip_site_assign = str(ap_row.get('Skip Site Assign', 'No')).strip().upper() == 'YES'
        has_required_fields = (
            str(ap_row.get('Device Name', '')).strip()
            and str(ap_row.get('New Floor ID', '')).strip()
            and str(ap_row.get('New Floor', '')).strip()
        )

        if has_required_fields and (assign_status.startswith('SUCCESS') or skip_site_assign):
            post_assign_verify_rows.append(ap_row)
        elif not ap_row['Post Assign Verify Status']:
            ap_row['Post Assign Verify Status'] = 'Skipped: Assign not successful or missing required fields'

    if post_assign_verify_rows:
        verify_poll_interval_seconds = 30
        verify_completed_indexes = set()
        verify_round = 0
        total_verify_targets = len(post_assign_verify_rows)

        print(
            f'Checking {total_verify_targets} AP row(s) for new floor location and X/Y/Z verification...'
        )
        logging.debug(
            f'Checking {total_verify_targets} AP row(s) for new floor location and X/Y/Z verification...'
        )

        while len(verify_completed_indexes) < total_verify_targets:
            verify_round += 1
            logging.debug(f'Post-assign verification round {verify_round}')

            for row_index, ap_row in enumerate(post_assign_verify_rows):
                if row_index in verify_completed_indexes:
                    continue

                device_name = str(ap_row.get('Device Name', '')).strip()
                new_floor_name = str(ap_row.get('New Floor', '')).strip()
                new_floor_id = str(ap_row.get('New Floor ID', '')).strip()

                expected_x = ap_row.get('New X', '')
                expected_y = ap_row.get('New Y', '')
                expected_z = ap_row.get('New Z', '')
                actual_location = ''
                actual_x = 'N/A'
                actual_y = 'N/A'
                actual_z = 'N/A'

                # Step 1: Verify device is moved to new floor location using get_device_detail
                location_ok = False
                device_detail = dnac.get_device_detail(identifier='nwDeviceName', searchBy=device_name)
                if isinstance(device_detail, dict):
                    actual_location = str(device_detail.get('location', '')).strip()
                    location_ok = actual_location == new_floor_name
                    if location_ok:
                        ap_row['Post Assign Location Verify Status'] = 'Match'
                    else:
                        ap_row['Post Assign Location Verify Status'] = (
                            f'Pending: expected={new_floor_name}, actual={actual_location}'
                        )
                else:
                    ap_row['Post Assign Location Verify Status'] = 'Pending: get_device_detail unavailable'

                # Step 2: Verify AP position has expected X/Y/Z on target floor
                position_ok = False
                position_output = dnac.get_access_points_positions(floor_id=new_floor_id, name=device_name)
                if isinstance(position_output, dict):
                    position_output = [position_output]
                elif not isinstance(position_output, list):
                    position_output = []

                matched_ap_position = None
                for candidate in position_output:
                    if not isinstance(candidate, dict):
                        continue
                    if str(candidate.get('name', '')).strip() == device_name:
                        matched_ap_position = candidate
                        break

                if isinstance(matched_ap_position, dict):
                    position_data = matched_ap_position.get('position', {})
                    if not isinstance(position_data, dict):
                        position_data = {}

                    actual_x = position_data.get('x', '')
                    actual_y = position_data.get('y', '')
                    actual_z = position_data.get('z', '')

                    x_ok = _values_equal(expected_x, actual_x)
                    y_ok = _values_equal(expected_y, actual_y)
                    z_ok = _values_equal(expected_z, actual_z)
                    position_ok = x_ok and y_ok and z_ok

                    if position_ok:
                        ap_row['Post Assign Position Verify Status'] = 'Match'
                    else:
                        ap_row['Post Assign Position Verify Status'] = (
                            f'Pending: expected=({expected_x},{expected_y},{expected_z}), '
                            f'actual=({actual_x},{actual_y},{actual_z})'
                        )
                else:
                    ap_row['Post Assign Position Verify Status'] = 'Pending: AP position not visible'

                if location_ok and position_ok:
                    ap_row['Post Assign Verify Status'] = 'Verified'
                    verify_completed_indexes.add(row_index)
                else:
                    ap_row['Post Assign Verify Status'] = 'Pending'
                ap_row['Post Assign Actual Location'] = actual_location
                ap_row['Post Assign Actual X'] = actual_x
                ap_row['Post Assign Actual Y'] = actual_y
                ap_row['Post Assign Actual Z'] = actual_z

            verified_count = len(verify_completed_indexes)
            verified_percent = (verified_count / total_verify_targets) * 100
            location_match_count = sum(
                1
                for row in post_assign_verify_rows
                if str(row.get('Post Assign Location Verify Status', '')).strip().upper() == 'MATCH'
            )
            position_match_count = sum(
                1
                for row in post_assign_verify_rows
                if str(row.get('Post Assign Position Verify Status', '')).strip().upper() == 'MATCH'
            )
            _print_status_line(
                f'  Progress: verified={verified_count}/{total_verify_targets} ({verified_percent:.2f}%) '
                f'| location_ok={location_match_count}/{total_verify_targets} '
                f'| position_ok={position_match_count}/{total_verify_targets}'
            )
            logging.debug(
                f'Post-assign verification progress: {verified_count}/{total_verify_targets} '
                f'({verified_percent:.2f}%)'
            )

            if verified_count >= total_verify_targets:
                print('\n  ✓ Final verification complete: all target AP rows are verified')
                logging.debug('Final verification complete: all target AP rows are verified')
                print('  Final actual values (reference):')
                for row_index, ap_row in enumerate(post_assign_verify_rows):
                    device_name = str(ap_row.get('Device Name', '')).strip()
                    actual_location = str(ap_row.get('Post Assign Actual Location', '')).strip()
                    actual_x = ap_row.get('Post Assign Actual X', 'N/A')
                    actual_y = ap_row.get('Post Assign Actual Y', 'N/A')
                    actual_z = ap_row.get('Post Assign Actual Z', 'N/A')
                    location_ok = str(ap_row.get('Post Assign Location Verify Status', '')).strip().upper() == 'MATCH'
                    position_ok = str(ap_row.get('Post Assign Position Verify Status', '')).strip().upper() == 'MATCH'
                    actual_location_display = actual_location if actual_location else '(empty)'
                    print(
                        f'  [{row_index + 1}/{total_verify_targets}] {device_name} | '
                        f'location={actual_location_display} | '
                        f'position=({actual_x},{actual_y},{actual_z}) | '
                        f'location_ok={location_ok} | position_ok={position_ok}'
                    )
                break

            for remaining_seconds in range(verify_poll_interval_seconds, 0, -1):
                minutes, seconds = divmod(remaining_seconds, 60)
                _print_status_line(
                    f'  Next final verification poll in {minutes:02d}:{seconds:02d} ...'
                )
                time.sleep(1)
            _print_status_line('  Next final verification poll in 00:00 ... running.')
    else:
        print('No rows qualified for final post-assign verification.')
        logging.debug('No rows qualified for final post-assign verification.')



    logging.debug(json.dumps(validated_input_ap_rows, indent=2))
    
    return  True
    
def dev_exit(DEV_STOP_AFTER_UNASSIGN_VERIFY):
    # Development-only: stop workflow here for testing.
    if DEV_STOP_AFTER_UNASSIGN_VERIFY:
        print('\n[DEV] Stopping workflow after unassign-location verification stage.')
        logging.info('[DEV] Stopping workflow after unassign-location verification stage.')
        return True

# Step 21/22 reference (moved from main workflow):
# Query planned AP position by floor and AP name, then compare with each row's Planned AP Position.
#
# print('\nComparing planned AP positions (DNAC vs row payload)...')
# logging.debug('Comparing planned AP positions (DNAC vs row payload)...')
#
# for index, ap_row in enumerate(validated_input_ap_rows, 1):
#     ap_row['Planned AP Position Compare Result'] = ap_row.get('Planned AP Position Compare Result', '')
#     ap_row['Planned AP Position Diff'] = ap_row.get('Planned AP Position Diff', '')
#
#     floor_id = str(ap_row.get('New Floor ID', '')).strip()
#     ap_name = str(ap_row.get('Device Name', '')).strip()
#     expected_planned_ap_position = ap_row.get('Planned AP Position')
#
#     if not floor_id:
#         ap_row['Planned AP Position Compare Result'] = 'Skipped: Missing New Floor ID'
#         ap_row['Planned AP Position Diff'] = 'N/A'
#         continue
#
#     if not ap_name:
#         ap_row['Planned AP Position Compare Result'] = 'Skipped: Missing Device Name'
#         ap_row['Planned AP Position Diff'] = 'N/A'
#         continue
#
#     if not isinstance(expected_planned_ap_position, dict) or not expected_planned_ap_position:
#         ap_row['Planned AP Position Compare Result'] = 'Skipped: Missing Planned AP Position'
#         ap_row['Planned AP Position Diff'] = 'N/A'
#         continue
#
#     api_output = dnac.get_planned_ap_position(floor_id=floor_id, name=ap_name)
#     if not isinstance(api_output, list) or not api_output:
#         ap_row['Planned AP Position Compare Result'] = 'Failed: No planned AP position returned'
#         ap_row['Planned AP Position Diff'] = 'N/A'
#         continue
#
#     api_item = None
#     for candidate in api_output:
#         if not isinstance(candidate, dict):
#             continue
#         if str(candidate.get('name', '')).strip() == ap_name:
#             api_item = candidate
#             break
#
#     if api_item is None:
#         api_item = api_output[0] if isinstance(api_output[0], dict) else None
#
#     if not isinstance(api_item, dict):
#         ap_row['Planned AP Position Compare Result'] = 'Failed: Invalid planned AP position payload'
#         ap_row['Planned AP Position Diff'] = 'N/A'
#         continue
#
#     differences = _compare_expected_vs_actual(expected_planned_ap_position, api_item)
#     if differences:
#         ap_row['Planned AP Position Compare Result'] = 'Mismatch'
#         ap_row['Planned AP Position Diff'] = '; '.join(differences)
#     else:
#         ap_row['Planned AP Position Compare Result'] = 'Match'
#         ap_row['Planned AP Position Diff'] = 'No differences'

#        result_data = move_ap_location_from_csv(dnac, args.file, map_supported_ap_data)


#
#
#
#def normalize_band_value(value):
#    try:
#        return float(value)
#    except (TypeError, ValueError):
#        return str(value)
#
#def resolve_antenna_name_from_supported_data(ap_type, band, supported_ap_items):
#    resolution = {
#        'name': None,
#        'candidates': [],
#        'requires_csv_update': False
#    }
#
#    if not ap_type:
#        return resolution
#
#    band_key = normalize_band_value(band)
#    matched_ap = None
#    for ap_item in supported_ap_items:
#        if str(ap_item.get('apType')).strip().lower() == str(ap_type).strip().lower():
#            matched_ap = ap_item
#            break
#    logging.debug(f'Matched AP for AP Type: {ap_type} -> {matched_ap}')
#    if not matched_ap:
#        logging.debug(f'No map supported AP entry found for AP Type: {ap_type}')
#        return resolution
#
#    patterns = matched_ap.get('attennaPatterns') or matched_ap.get('antennaPatterns') or []
#    matched_pattern = None
#    for pattern in patterns:
#        pattern_band = pattern.get('band')
#        if pattern_band is None:
#            pattern_bands = pattern.get('bands', []) or []
#            pattern_band = pattern_bands[0] if pattern_bands else None
#
#        if pattern_band is None:
#            continue
#
#        if normalize_band_value(pattern_band) == band_key:
#            matched_pattern = pattern
#            break
#
#    if not matched_pattern:
#        logging.debug(f'No antenna pattern found for AP Type: {ap_type}, band: {band}')
#        return resolution
#
#    names = matched_pattern.get('names', []) or []
#    if len(names) == 1:
#        resolution['name'] = names[0]
#        return resolution
#
#    if len(names) > 1:
#        resolution['candidates'] = names
#        resolution['requires_csv_update'] = True
#
#    return resolution
#
#def move_ap_location_from_csv(dnac, csv_file, map_supported_ap_data):
#    '''
#    Process AP location changes by moving APs to new maps/floors with updated positions.
#    
#    Operations performed:
#    1. Read CSV and lookup device UUIDs and site IDs from DNA Center
#    2. Unassign devices from current sites (if assigned)
#    3. Assign devices to new sites/floors (batched, max 100 per request)
#    4. Retrieve current AP positions from new floors
#    5. Update AP positions with new X/Y coordinates from CSV (batched, max 100 per request)
#    6. Save results with comprehensive status tracking
#    
#    Required CSV columns:
#    - Device Name: AP hostname in DNA Center
#    - New Floor: Target floor location path (e.g., Global/Site/Building/Floor1)
#    - New X: New X coordinate for AP position (optional)
#    - New Y: New Y coordinate for AP position (optional)
#    
#    Output CSV includes: Device UUID, Device IP, Current Location, Site IDs, 
#    Unassign/Assign/Position Update status and task IDs for all operations.
#    '''
#    results = []
#    
#    try:
#        with open(csv_file, 'r', encoding='utf-8-sig') as file:
#            reader = csv.DictReader(file)
#            fieldnames = reader.fieldnames or []
#            
#            # Validate required columns
#            if 'Device Name' not in fieldnames:
#                print(f'Error: CSV file must contain "Device Name" column')
#                logging.debug(f'Error: CSV file must contain "Device Name" column')
#                print(f'Found columns: {", ".join(fieldnames)}')
#                logging.debug(f'Found columns: {", ".join(fieldnames)}')
#                return
#            
#            if 'New Floor' not in fieldnames:
#                print(f'Error: CSV file must contain "New Floor" column')
#                logging.debug(f'Error: CSV file must contain "New Floor" column')
#                print(f'Found columns: {", ".join(fieldnames)}')
#                logging.debug(f'Found columns: {", ".join(fieldnames)}')
#                return
#            
#            rows = list(reader)
#            total_rows = len(rows)
#            
#            if total_rows == 0:
#                print('No devices found in CSV file.')
#                logging.debug('No devices found in CSV file.')
#                return
#            
#            print(f'\nFound {total_rows} device(s) to process\n')
#            logging.debug(f'Found {total_rows} device(s) to process')
#            print('Fetching device UUIDs from DNA Center...')
#            logging.debug('Fetching device UUIDs from DNA Center...')
#            print('='*80)
#            
#            # Cache for site IDs to avoid duplicate queries
#            site_id_cache = {}
#            
#            for i, row in enumerate(rows, 1):
#                device_name = row.get('Device Name', '').strip()
#                new_floor = row.get('New Floor', '').strip()
#                
#                if not device_name:
#                    print(f'[{i}/{total_rows}] Row {i}: Skipping - missing device name')
#                    logging.debug(f'[{i}/{total_rows}] Row {i}: Skipping - missing device name')
#                    row['Device UUID'] = 'ERROR: Missing Device UUID'
#                    row['Get Device Status'] = 'Failed'
#                    row['New Floor ID'] = 'ERROR: Missing Floor ID'
#                    row['Get Site Status'] = 'Failed'
#                    results.append(row)
#                    continue
#                
#                if not new_floor:
#                    print(f'[{i}/{total_rows}] Row {i}: Skipping - missing new floor')
#                    logging.debug(f'[{i}/{total_rows}] Row {i}: Skipping - missing new floor')
#                    row['Device UUID'] = 'ERROR: Missing Device UUID'
#                    row['Get Device Status'] = 'Failed'
#                    row['New Floor ID'] = 'ERROR: Missing new floor'
#                    row['Get Site Status'] = 'Failed'
#                    results.append(row)
#                    continue
#                
#                print(f'[{i}/{total_rows}] Processing: {device_name} -> {new_floor}')
#                logging.debug(f'[{i}/{total_rows}] Processing: {device_name} -> {new_floor}')
#                
#                # Query DNAC for device by name using get_device_detail
#                device_detail = dnac.get_device_detail(identifier="nwDeviceName", searchBy=device_name)
#                
#                if device_detail is None:
#                    # Fallback: query device list by hostname
#                    print(f'  ! get_device_detail returned None for "{device_name}", retrying with get_device_list...')
#                    logging.debug(f'  ! get_device_detail returned None for "{device_name}", retrying with get_device_list...')
#                    device_list_result = dnac.get_device_list(hostname=device_name)
#                    if device_list_result and len(device_list_result) > 0:
#                        device_detail_fallback = device_list_result[0]
#                        device_uuid = device_detail_fallback.get('id', 'None')
#                        hostname = device_detail_fallback.get('hostname', device_name)
#                        mgmt_ip = device_detail_fallback.get('managementIpAddress', 'N/A')
#                        location = device_detail_fallback.get('locationName', 'None')
#                        mac_address = device_detail_fallback.get('apEthernetMacAddress', 'N/A')
#                        print(f'  ✓ Found (fallback): {hostname} ({mgmt_ip})')
#                        logging.debug(f'  [OK] Found (fallback): {hostname} ({mgmt_ip})')
#                        print(f'  ✓ UUID: {device_uuid}')
#                        logging.debug(f'  [OK] UUID: {device_uuid}')
#                        print(f'  ✓ MAC Address: {mac_address}')
#                        logging.debug(f'  [OK] MAC Address: {mac_address}')
#                        row['MAC Address'] = mac_address
#                        row['Device UUID'] = device_uuid
#                        row['Device IP'] = mgmt_ip
#                        row['Current Device Location'] = location
#                        row['Get Device Status'] = 'Success'
#
#                        # Query Current AP Position and Radios object using current floor and hostname
#                        row['Current AP Position and Radios'] = {}
#                        if location and location not in ['None', 'N/A', ''] and hostname and hostname not in ['N/A', '']:
#                            floor_id = dnac.get_siteid_by_name(site_name=location)
#                            if floor_id:
#                                row['Current Device Location ID'] = floor_id
#                                existing_ap_location = dnac.get_access_points_positions(
#                                    floor_id=floor_id,
#                                    name=hostname
#                                )
#                                if existing_ap_location is not None:
#                                    ap_data = existing_ap_location[0] if isinstance(existing_ap_location, list) and len(existing_ap_location) > 0 else existing_ap_location
#                                    # Remove unwanted attributes
#                                    if isinstance(ap_data, dict):
#                                        ap_data.pop('id', None)
#                                        ap_data.pop('name', None)
#                                        ap_data.pop('macAddress', None)
#                                        ap_data.pop('model', None)
#                                    row['Current AP Position and Radios'] = ap_data
#                    else:
#                        print(f'  ✗ API Error or Not Found - Device "{device_name}" not found in DNA Center')
#                        logging.debug(f'  [FAIL] API Error or Not Found - Device "{device_name}" not found in DNA Center')
#                        row['Device UUID'] = 'ERROR: Device UUID not found or API query failed'
#                        row['Get Device Status'] = 'Not Found'
#                else:
#                    # Extract device information from device_detail response
#                    device_uuid = device_detail.get('nwDeviceId', 'None')
#                    hostname = device_detail.get('nwDeviceName', device_name)
#                    mgmt_ip = device_detail.get('managementIpAddr', 'N/A')
#                    location = device_detail.get('location', 'None')
#                    mac_address = device_detail.get('ethernetMac', 'N/A')
#                    print(f'  ✓ Found: {hostname} ({mgmt_ip})')
#                    logging.debug(f'  [OK] Found: {hostname} ({mgmt_ip})')
#                    print(f'  ✓ UUID: {device_uuid}')
#                    logging.debug(f'  [OK] UUID: {device_uuid}')
#                    print(f'  ✓ MAC Address: {mac_address}')
#                    logging.debug(f'  [OK] MAC Address: {mac_address}')
#                    row['MAC Address'] = mac_address
#                    row['Device UUID'] = device_uuid
#                    row['Device IP'] = mgmt_ip
#                    row['Current Device Location'] = location
#                    row['Get Device Status'] = 'Success'
#
#                    # Query Current AP position and radios object using current floor and hostname
#                    row['Current AP Position and Radios'] = {}
#                    if location and location not in ['None', 'N/A', ''] and hostname and hostname not in ['N/A', '']:
#                        floor_id = dnac.get_siteid_by_name(site_name=location)
#                        if floor_id:
#                            row['Current Device Location ID'] = floor_id
#                            existing_ap_location = dnac.get_access_points_positions(
#                                floor_id=floor_id,
#                                name=hostname
#                            )
#                            if existing_ap_location is not None:
#                                ap_data = existing_ap_location[0] if isinstance(existing_ap_location, list) and len(existing_ap_location) > 0 else existing_ap_location
#                                # Remove unwanted attributes
#                                if isinstance(ap_data, dict):
#                                    ap_data.pop('id', None)
#                                    ap_data.pop('name', None)
#                                    ap_data.pop('macAddress', None)
#                                    ap_data.pop('model', None)
#                                row['Current AP Position and Radios'] = ap_data
#                
#                # Get site ID for new floor location (use cache if available)
#                if new_floor in site_id_cache:
#                    site_id = site_id_cache[new_floor]
#                    print(f'  → Using cached Site ID for: {new_floor}')
#                    logging.debug(f'  -> Using cached Site ID for: {new_floor}')
#                    print(f'  ✓ Site ID: {site_id}')
#                    logging.debug(f'  [OK] Site ID: {site_id}')
#                    row['New Floor ID'] = site_id
#                    row['Get Site Status'] = 'Success (Cached)'
#                else:
#                    print(f'  → Fetching Site ID for: {new_floor}')
#                    logging.debug(f'  -> Fetching Site ID for: {new_floor}')
#                    site_id = dnac.get_siteid_by_name(site_name=new_floor)
#                    
#                    if site_id:
#                        print(f'  ✓ Site ID: {site_id}')
#                        logging.debug(f'  [OK] Site ID: {site_id}')
#                        site_id_cache[new_floor] = site_id  # Cache for future use
#                        row['New Floor ID'] = site_id
#                        row['Get Site Status'] = 'Success'
#                    else:
#                        print(f'  ✗ Site Not Found - "{new_floor}" not found in DNA Center')
#                        logging.debug(f'  [FAIL] Site Not Found - "{new_floor}" not found in DNA Center')
#                        row['New Floor ID'] = 'ERROR: Site not found'
#                        row['Get Site Status'] = 'Not Found'
#                
#                results.append(row)
#            
#            print('='*80)
#            
#            # Unassign devices from current site if they have a location
#            print('\n' + '='*80)
#             
#            print('UNASSIGNING DEVICES FROM CURRENT SITES')
#            logging.debug('UNASSIGNING DEVICES FROM CURRENT SITES')
#            print('='*80)
#            
#            devices_to_unassign = [r for r in results if r.get('Current Device Location') and 
#                                   r.get('Current Device Location') not in ['None', 'N/A', ''] and
#                                   r.get('Device UUID') and 
#                                   not r.get('Device UUID', '').startswith('ERROR')]
#            
#            if devices_to_unassign:
#                unassign_floor_ap_map = {}
#                print(f'\nFound {len(devices_to_unassign)} device(s) with current site assignment')
#                logging.debug(f'Found {len(devices_to_unassign)} device(s) with current site assignment')
#                
#                for i, device_row in enumerate(devices_to_unassign, 1):
#                    device_uuid = device_row.get('Device UUID')
#                    device_name = device_row.get('Device Name', 'Unknown')
#                    current_location = device_row.get('Current Device Location')
#                    current_location_id = device_row.get('Current Device Location ID')
#
#                    if current_location_id and current_location_id not in ['None', 'N/A', '']:
#                        if current_location_id not in unassign_floor_ap_map:
#                            unassign_floor_ap_map[current_location_id] = []
#                        unassign_floor_ap_map[current_location_id].append(device_name)
#                    
#                    print(f'\n[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
#                    logging.debug(f'[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
#                    print(f'  Current Location: {current_location}')
#                    logging.debug(f'  Current Location: {current_location}')
#                    print(f'  Current Location ID: {current_location_id}')
#                    logging.debug(f'  Current Location ID: {current_location_id}')
#                    print(f'  Device UUID: {device_uuid}')
#                    logging.debug(f'  Device UUID: {device_uuid}')
#                    
#                    # Unassign device from site
#                    unassign_result = dnac.unassign_device_from_site(device_ids=[device_uuid])
#                    
#                    if unassign_result and 'taskId' in unassign_result:
#                        task_id = unassign_result['taskId']
#                        print(f'  ✓ Unassign task created: {task_id}')
#                        logging.debug(f'  [OK] Unassign task created: {task_id}')
#                        print(f'  → Monitoring task status...')
#                        logging.debug(f'  -> Monitoring task status...')
#                        
#                        # Poll task status until completion
#                        max_wait = 120  # 2 minutes max wait
#                        poll_interval = 5  # Check every 5 seconds
#                        start_time = time.time()
#                        
#                        while time.time() - start_time < max_wait:
#                            task_info = dnac.get_tasks_by_id(task_id)
#                            
#                            if task_info:
#                                task_status = task_info.get('status', '').upper()
#                                
#                                if task_status == 'SUCCESS':
#                                    print(f'  ✓ Unassign completed successfully')
#                                    logging.debug(f'  [OK] Unassign completed successfully')
#                                    device_row['Unassign Status'] = 'Success'
#                                    device_row['Unassign Task ID'] = task_id
#                                    break
#                                elif task_status == 'FAILURE':
#                                    error_msg = task_info.get('failureReason', 'Unknown error')
#                                    print(f'  ✗ Unassign failed: {error_msg}')
#                                    logging.debug(f'  [FAIL] Unassign failed: {error_msg}')
#                                    device_row['Unassign Status'] = f'Failed: {error_msg}'
#                                    device_row['Unassign Task ID'] = task_id
#                                    break
#                                else:
#                                    print(f'  → Task status: {task_status}')
#                                    logging.debug(f'  -> Task status: {task_status}')
#                                    time.sleep(poll_interval)
#                            else:
#                                print(f'  ! Warning: Could not retrieve task status')
#                                logging.debug(f'  ! Warning: Could not retrieve task status')
#                                time.sleep(poll_interval)
#                        
#                        # Check if we timed out
#                        if time.time() - start_time >= max_wait:
#                            print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                            logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                            device_row['Unassign Status'] = 'Timeout'
#                            device_row['Unassign Task ID'] = task_id
#                    else:
#                        print(f'  ✗ Failed to create unassign task')
#                        logging.debug(f'  [FAIL] Failed to create unassign task')
#                        device_row['Unassign Status'] = 'Failed to create task'
#                        device_row['Unassign Task ID'] = 'N/A'
#
#                # Get planned AP data for each floor involved in unassignment
#                logging.debug(f'Retrieving planned AP data for unassign floors: {list(unassign_floor_ap_map.keys())}')
#                unassign_floor_planned_ap_data = {}
#                if unassign_floor_ap_map:
#                    print('\nRetrieving planned AP data for unassign floors...')
#                    logging.debug('Retrieving planned AP data for unassign floors...')
#                    for floor_id in unassign_floor_ap_map:
#                        planned_ap_data = dnac.get_planned_access_points_for_floor(floor_id)
#                        unassign_floor_planned_ap_data[floor_id] = planned_ap_data
#                        print(f'  - Floor ID {floor_id}: planned AP data retrieved')
#                        logging.debug(f'  - Floor ID {floor_id}: planned AP data retrieved')
#
#                        # Remove planned AP entries that match devices being unassigned from this floor
#                        if isinstance(unassign_floor_planned_ap_data[floor_id], list):
#                            for item in unassign_floor_planned_ap_data[floor_id]:
#                                attributes = item.get('attributes', {}) if isinstance(item, dict) else {}
#                                planned_ap_name = attributes.get('name')
#                                planned_access_point_uuid = attributes.get('instanceUuid')
#
#                                if (
#                                    planned_ap_name in unassign_floor_ap_map[floor_id]
#                                    and planned_access_point_uuid
#                                ):
#                                    delete_planned_ap_task_id = dnac.delete_planned_access_point_for_floor(
#                                        floor_id=floor_id,
#                                        planned_access_point_uuid=planned_access_point_uuid
#                                    )
#                                    print(
#                                        f'    - Deleted planned AP: {planned_ap_name} '
#                                        f'(instanceUuid: {planned_access_point_uuid}, taskId: {delete_planned_ap_task_id})'
#                                    )
#                                    logging.debug(
#                                        f'Deleted planned AP: {planned_ap_name}, floorId: {floor_id}, '
#                                        f'instanceUuid: {planned_access_point_uuid}, taskId: {delete_planned_ap_task_id}'
#                                    )
#
#                                    if delete_planned_ap_task_id:
#                                        print('      -> Monitoring delete planned AP task status...')
#                                        logging.debug('      -> Monitoring delete planned AP task status...')
#
#                                        max_wait = 120  # 2 minutes max wait
#                                        poll_interval = 5  # Check every 5 seconds
#                                        start_time = time.time()
#
#                                        while time.time() - start_time < max_wait:
#                                            delete_task_info = dnac.get_tasks_by_id(delete_planned_ap_task_id)
#
#                                            if delete_task_info:
#                                                delete_task_status = delete_task_info.get('status', '').upper()
#
#                                                if delete_task_status == 'SUCCESS':
#                                                    print(
#                                                        f'      ✓ Delete planned AP completed successfully '
#                                                        f'(taskId: {delete_planned_ap_task_id})'
#                                                    )
#                                                    logging.debug(
#                                                        f'      [OK] Delete planned AP completed successfully '
#                                                        f'(taskId: {delete_planned_ap_task_id})'
#                                                    )
#                                                    break
#                                                elif delete_task_status == 'FAILURE':
#                                                    delete_error_msg = delete_task_info.get('failureReason', 'Unknown error')
#                                                    print(
#                                                        f'      ✗ Delete planned AP failed: {delete_error_msg} '
#                                                        f'(taskId: {delete_planned_ap_task_id})'
#                                                    )
#                                                    logging.debug(
#                                                        f'      [FAIL] Delete planned AP failed: {delete_error_msg} '
#                                                        f'(taskId: {delete_planned_ap_task_id})'
#                                                    )
#                                                    break
#                                                else:
#                                                    print(f'      -> Task status: {delete_task_status}')
#                                                    logging.debug(f'      -> Task status: {delete_task_status}')
#                                                    time.sleep(poll_interval)
#                                            else:
#                                                print('      ! Warning: Could not retrieve delete task status')
#                                                logging.debug('      ! Warning: Could not retrieve delete task status')
#                                                time.sleep(poll_interval)
#
#                                        if time.time() - start_time >= max_wait:
#                                            print(
#                                                f'      ! Timeout: Delete task did not complete within {max_wait} seconds '
#                                                f'(taskId: {delete_planned_ap_task_id})'
#                                            )
#                                            logging.debug(
#                                                f'      ! Timeout: Delete task did not complete within {max_wait} seconds '
#                                                f'(taskId: {delete_planned_ap_task_id})'
#                                            )
#                                    else:
#                                        print(
#                                            f'      ! Warning: delete taskId not returned for planned AP '
#                                            f'{planned_ap_name} (instanceUuid: {planned_access_point_uuid})'
#                                        )
#                                        logging.debug(
#                                            f'      ! Warning: delete taskId not returned for planned AP '
#                                            f'{planned_ap_name} (instanceUuid: {planned_access_point_uuid})'
#                                        )
#                                else:
#                                    print(f'    - No matching planned AP found for deletion on floor ID {floor_id}')
#                                    logging.debug(f'    - No matching planned AP found for deletion on floor ID {floor_id}')
#                        else:
#                            print(f'  ! Warning: No planned AP data returned for floor ID {floor_id}')
#                            logging.debug(f'  ! Warning: No planned AP data returned for floor ID {floor_id}')
#            else:
#                unassign_floor_planned_ap_data = {}
#                print('\nNo devices found with current site assignments to unassign')
#                logging.debug('No devices found with current site assignments to unassign')
#            
#            print('='*80)
#
#
##XXXXXXXXXXXXXXXX
#            # Retrieve AP positions for all new sites
#            print('\n' + '='*80)
#
#            print('RETRIEVING AP POSITIONS FROM NEW SITES')
#            logging.debug('RETRIEVING AP POSITIONS FROM NEW SITES')
#            print('='*80)
#
#            # Get unique floor IDs that were successfully assigned
#            successfully_assigned_floors = {}
#            for device_row in results:
#                assign_status = device_row.get('Assign Status', '')
#                floor_id = device_row.get('New Floor ID', '')
#                floor_name = device_row.get('New Floor', '')
#                device_name = device_row.get('Device Name', '')
#
#                # Only get positions for successfully assigned devices
#                if (assign_status == 'Success' and
#                    floor_id and
#                        not floor_id.startswith('ERROR')):
#
#                    if floor_id not in successfully_assigned_floors:
#                        successfully_assigned_floors[floor_id] = {
#                            'name': floor_name,
#                            'devices': []
#                        }
#                    successfully_assigned_floors[floor_id]['devices'].append(device_row)
#
#            if successfully_assigned_floors:
#                print(f'\nRetrieving AP positions for {len(successfully_assigned_floors)} floor(s)')
#                logging.debug(f'Retrieving AP positions for {len(successfully_assigned_floors)} floor(s)')
#
#                for floor_id, floor_info in successfully_assigned_floors.items():
#                    floor_name = floor_info['name']
#                    device_list = floor_info['devices']
#
#                    print(f'\n{"="*80}')
#
#                    print(f'Floor: {floor_name}')
#                    logging.debug(f'Floor: {floor_name}')
#                    print(f'Floor ID: {floor_id}')
#                    logging.debug(f'Floor ID: {floor_id}')
#                    print(f'{"="*80}')
#
#                    print(f'  → Fetching AP positions...')
#                    logging.debug(f'  -> Fetching AP positions...')
#                    ap_positions = dnac.get_access_points_positions(floor_id=floor_id)
#                    if ap_positions is not None:
#                        if isinstance(ap_positions, list) and len(ap_positions) > 0:
#                            print(f'  ✓ Retrieved {len(ap_positions)} AP position(s)')
#                            logging.debug(f'  [OK] Retrieved {len(ap_positions)} AP position(s)')
#
#                            # Create a lookup dictionary by device name or MAC address
#                            ap_position_map = {}
#                            for ap_pos in ap_positions:
#                                logging.debug(f'AP Position Data: {ap_pos}')
#                                # Try to map by name first
#                                ap_name = ap_pos.get('name', '')
#                                ap_mac = ap_pos.get('macAddress', '')
#
#                                if ap_name:
#                                    ap_position_map[ap_name] = ap_pos
#                                if ap_mac:
#                                    ap_position_map[ap_mac] = ap_pos
#
#                            # Update device rows with AP position data
#                            for device_row in device_list:
#                                device_name = device_row.get('Device Name', '')
#                                device_uuid = device_row.get('Device UUID', '')
#
#                                # Try to find matching AP position data
#                                ap_pos_data = ap_position_map.get(device_name)
#
#                                if ap_pos_data:
#                                    print(f'  ✓ Found position for: {device_name}')
#                                    logging.debug(f'  [OK] Found position for: {device_name}')
#                                    # Store position as dictionary
#                                    device_row['AP Position'] = ap_pos_data.get('position', {})
#                                    # Store radios as list
#                                    device_row['AP Radios'] = ap_pos_data.get('radios', [])
#                                    # Store ap type
#                                    device_row['AP Type'] = ap_pos_data.get('type', '')
#                                    current_ap_radios = []
#                                    current_ap_position_radios = device_row.get('Current AP Position and Radios') or {}
#                                    if isinstance(current_ap_position_radios, dict):
#                                        current_ap_radios = current_ap_position_radios.get('radios', []) or []
#                                    logging.debug(f'current_ap_radios: {current_ap_radios}')
#                                    current_radios_by_bands = {}
#                                    for current_radio in current_ap_radios:
#                                        current_bands = current_radio.get('bands', []) or []
#                                        current_antenna = current_radio.get('antenna') or current_radio.get('attenna') or {}
#                                        current_antenna_name = current_antenna.get('name', '')
#                                        if current_bands and current_antenna_name:
#                                            current_radios_by_bands[tuple(current_bands)] = current_antenna_name
#
#                                    skip_ap_position_update = False
#                                    for radio in device_row['AP Radios']:
#                                        logging.debug(f'AP Radio Data: {radio}')
#                                        antenna_data = radio.get('antenna') or radio.get('attenna')
#                                        if not antenna_data:
#                                            antenna_data = {}
#                                            radio['antenna'] = antenna_data
#
#                                        logging.debug(f'AP Radio Antenna Data: {antenna_data}')
#
#                                        bands = radio.get('bands', []) or []
#                                        if not antenna_data.get('name') and bands:
#                                            logging.debug(f'antenna_data.name is empty. Checking Antenna name for AP Radio Bands: {bands}')
#                                            matched_name = current_radios_by_bands.get(tuple(bands))
#                                            logging.debug(f'Matched Antenna Name: {matched_name}')
#                                            if matched_name:
#                                                antenna_data['name'] = matched_name
#                                                radio['antenna'] = antenna_data
#                                                logging.debug(f'AP Radio Antenna Name Backfilled From Current AP Position and Radios: {matched_name}')
#                                            else:
#                                                ap_type = device_row.get('AP Type', '')
#                                                logging.debug(f'resolving antenna name from supported data for AP Type: {ap_type}, Band: {bands[0]}')
#                                                resolution = resolve_antenna_name_from_supported_data(ap_type, bands[0], map_supported_ap_data)
#                                                supported_antenna_name = resolution.get('name')
#                                                if supported_antenna_name:
#                                                    antenna_data['name'] = supported_antenna_name
#                                                    radio['antenna'] = antenna_data
#                                                    logging.debug(f'AP Radio Antenna Name Backfilled From map_supported_ap_data: {supported_antenna_name}')
#                                                elif resolution.get('requires_csv_update'):
#                                                    candidates = resolution.get('candidates', [])
#                                                    print(f'  ! Multiple supported antenna names found for {device_name} (AP Type: {ap_type}, Band: {bands[0]}).')
#                                                    print('  ! Please update the CSV with the desired antenna name and run again. Skipping position update for this AP.')
#                                                    print(f'  ! Supported antenna names: {", ".join(candidates)}')
#                                                    logging.debug(f'Multiple supported antenna names found for {device_name} (AP Type: {ap_type}, Band: {bands[0]}): {candidates}')
#                                                    device_row['AP Position Status'] = 'Skipped: Update CSV with antenna name'
#                                                    device_row['Planned AP Add Status'] = 'Skipped: Multiple supported antenna names'
#                                                    skip_ap_position_update = True
#                                                    break
#                                    if not skip_ap_position_update:
#                                        device_row['AP Position Status'] = 'Retrieved'
#                                else:
#                                    print(f'  ✗ No position found for: {device_name}')
#                                    logging.debug(f'  [FAIL] No position found for: {device_name}')
#                                    device_row['AP Position'] = {}
#                                    device_row['AP Radios'] = []
#                                    device_row['AP Position Status'] = 'Not Found'
#                        else:
#                            print(f'  ! No AP positions found for this floor')
#                            logging.debug(f'  ! No AP positions found for this floor')
#                            for device_row in device_list:
#                                device_row['AP Position'] = {}
#                                device_row['AP Radios'] = []
#                                device_row['AP Position Status'] = 'No Data'
#                    else:
#                        print(f'  ✗ Failed to retrieve AP positions')
#                        logging.debug(f'  [FAIL] Failed to retrieve AP positions')
#                        for device_row in device_list:
#                            device_row['AP Position'] = {}
#                            device_row['AP Radios'] = []
#                            device_row['AP Position Status'] = 'API Error'
#                
#                print(f'\n{"="*80}')
#                
#                print(f'AP POSITION RETRIEVAL COMPLETE')
#                logging.debug(f'AP POSITION RETRIEVAL COMPLETE')
#                print(f'{"="*80}')
#                
#            else:
#                print('\nNo successfully assigned devices to retrieve AP positions for')
#                logging.debug('No successfully assigned devices to retrieve AP positions for')
#
#            print('='*80)
#
#            # Update AP positions for all floors
#            print('\n' + '='*80)
#
#            print('UPDATING AP POSITIONS')
#            logging.debug('UPDATING AP POSITIONS')
#            print('='*80)
#
#            # Group devices by floor_id that have valid position data
#            floors_to_update = {}
#            for device_row in results:
#                ap_position_status = device_row.get('AP Position Status', '')
#                floor_id = device_row.get('New Floor ID', '')
#                floor_name = device_row.get('New Floor', '')
#
#                # Only include devices with retrieved position data and valid floor IDs
#                if (ap_position_status == 'Retrieved' and 
#                    floor_id and 
#                    not floor_id.startswith('ERROR')):
#
#                    if floor_id not in floors_to_update:
#                        floors_to_update[floor_id] = {
#                            'name': floor_name,
#                            'devices': []
#                        }
#                    floors_to_update[floor_id]['devices'].append(device_row)
#            
#            if floors_to_update:
#                print(f'\nPreparing to update AP positions for {len(floors_to_update)} floor(s)')
#                logging.debug(f'Preparing to update AP positions for {len(floors_to_update)} floor(s)')
#                
#                floor_num = 0
#                
#                for floor_id, floor_info in floors_to_update.items():
#                    floor_num += 1
#                    floor_name = floor_info['name']
#                    device_list = floor_info['devices']
#                    
#                    # Build payload with devices that have position data
#                    aps_to_update = []
#                    device_map = {}  # Map to track which devices are in which batch
#                    
#                    for device_row in device_list:
#                        ap_position = device_row.get('AP Position')
#                        ap_radios = device_row.get('AP Radios')
#                        device_uuid = device_row.get('Device UUID', '')
#                        device_name = device_row.get('Device Name', '')
#                        device_mac = device_row.get('MAC Address', '')
#                        new_x = device_row.get('New X', '')
#                        new_y = device_row.get('New Y', '')
#                        
#                        if ap_position and device_uuid:
#                            # Update position with new X and Y coordinates from CSV
#                            updated_position = ap_position.copy()
#                            
#                            # Convert new X and Y to float if provided
#                            try:
#                                if new_x:
#                                    updated_position['x'] = float(new_x)
#                                if new_y:
#                                    updated_position['y'] = float(new_y)
#                            except (ValueError, TypeError) as e:
#                                logging.warning(f'Invalid X/Y coordinates for {device_name}: X={new_x}, Y={new_y}')
#                            
#                            ap_update_data = {
#                                'name': device_name,
#                                'macAddress': device_mac,
#                                'type': device_row.get('AP Type', ''),
#                                'position': updated_position
#                            }
#
#                            # Map radios to planned AP format
#                            if ap_radios:
#                                ap_radios_updated = []
#                                for radio in ap_radios:
#                                    antenna = radio.get('antenna') or {}
#                                    planned_radio = {
#                                        'bands': radio.get('bands', []),
#                                        'channel': int(radio.get('channel') or 0),
#                                        'txPower': int(radio.get('txPower') or 0),
#                                        'antenna': {
#                                            'name': antenna.get('name', ''),
#                                            'azimuth': float(antenna.get('azimuth', 0)),
#                                            'elevation': float(antenna.get('elevation', 0))
#                                        }
#                                    }
#                                    ap_radios_updated.append(planned_radio)
#                                logging.debug(f'AP Radios Updated for {device_name}: {ap_radios_updated}')
#                                ap_update_data['radios'] = ap_radios_updated
#
#                            aps_to_update.append(ap_update_data)
#                            device_map[device_name] = device_row
#                    
#                    if aps_to_update:
#                        print(f'\n{"="*80}')
#                        
#                        print(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
#                        logging.debug(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
#                        print(f'Floor ID: {floor_id}')
#                        logging.debug(f'Floor ID: {floor_id}')
#                        print(f'APs to update: {len(aps_to_update)}')
#                        logging.debug(f'APs to update: {len(aps_to_update)}')
#                        print(f'{"="*80}')
#                        
#                        
#                        # Process in batches of 100 (API limit)
#                        batch_size = 100
#                        for batch_num in range(0, len(aps_to_update), batch_size):
#                            batch_aps = aps_to_update[batch_num:batch_num + batch_size]
#                            
#                            print(f'\nBatch {batch_num//batch_size + 1}: Updating {len(batch_aps)} AP(s)...')
#                            logging.debug(f'Batch {batch_num//batch_size + 1}: Updating {len(batch_aps)} AP(s)...')
#                            for ap_data in batch_aps:
#                                print(f'  - Device Name: {ap_data.get("name", "Unknown")}')
#                                logging.debug(f'  - Device Name: {ap_data.get("name", "Unknown")}')
#                                print(f'    MAC Address: {ap_data.get("macAddress", "Unknown")}')
#                                logging.debug(f'    MAC Address: {ap_data.get("macAddress", "Unknown")}')
#                            
#                            print(f'\n  → Adding planned AP positions...')
#                            logging.debug(f'  -> Adding planned AP positions...')
#
#                            # Call the add_planned_access_points_positions API
#                            add_task_id = dnac.add_planned_access_points_positions(
#                                floor_id=floor_id,
#                                positions_data=batch_aps
#                            )
#
#                            if add_task_id:
#                                if add_task_id:
#                                    print(f'  ✓ Add Planned AP positions task created: {add_task_id}')
#                                    logging.debug(f'  [OK] Add Planned AP positions task created: {add_task_id}')
#                                    print(f'  → Monitoring task status...')
#                                    logging.debug(f'  -> Monitoring task status...')
#                                    
#                                    # Poll task status until completion
#                                    max_wait = 120  # 2 minutes max wait
#                                    poll_interval = 5  # Check every 5 seconds
#                                    start_time = time.time()
#                                    
#                                    while time.time() - start_time < max_wait:
#                                        task_info = dnac.get_tasks_by_id(add_task_id)
#                                        
#                                        if task_info:
#                                            task_status = task_info.get('status', '').upper()
#                                            
#                                            if task_status == 'SUCCESS':
#                                                print(f'  ✓ AP positions updated successfully')
#                                                logging.debug(f'  [OK] AP positions updated successfully')
#                                                # Update status for devices in this batch
#                                                for ap_data in batch_aps:
#                                                    device_name = ap_data.get('name')
#                                                    if device_name in device_map:
#                                                        device_map[device_name]['Planned AP Add Status'] = 'Success'
#                                                        device_map[device_name]['Planned AP Add Task ID'] = add_task_id
#                                                break
#                                            elif task_status == 'FAILURE':
#                                                error_msg = task_info.get('failureReason', 'Unknown error')
#                                                print(f'  ✗ Update failed: {error_msg}')
#                                                logging.debug(f'  [FAIL] Update failed: {error_msg}')
#                                                for ap_data in batch_aps:
#                                                    ap_name = ap_data.get('name')
#                                                    if ap_name in device_map:
#                                                        device_map[ap_name]['Planned AP Add Status'] = f'Failed: {error_msg}'
#                                                        device_map[ap_name]['Planned AP Add Task ID'] = add_task_id
#                                                break
#                                            else:
#                                                print(f'  → Task status: {task_status}')
#                                                logging.debug(f'  -> Task status: {task_status}')
#                                                time.sleep(poll_interval)
#                                        else:
#                                            print(f'  ! Warning: Could not retrieve task status')
#                                            logging.debug(f'  ! Warning: Could not retrieve task status')
#                                            time.sleep(poll_interval)
#                                    
#                                    # Check if we timed out
#                                    if time.time() - start_time >= max_wait:
#                                        print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                                        logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                                        for ap_data in batch_aps:
#                                            ap_name = ap_data.get('name')
#                                            if ap_name in device_map:
#                                                device_map[ap_name]['Planned AP Add Status'] = 'Timeout'
#                                                device_map[ap_name]['Planned AP Add Task ID'] = add_task_id
#                            else:
#                                print(f'  ✗ Failed to add planned AP positions (no taskId returned)')
#                                logging.debug(f'  [FAIL] Failed to add planned AP positions (no taskId returned)')
#                                for ap_data in batch_aps:
#                                    ap_name = ap_data.get('name')
#                                    if ap_name in device_map:
#                                        device_map[ap_name]['Planned AP Add Status'] = 'Failed to create request'
#                                        device_map[ap_name]['Planned AP Add Task ID'] = 'N/A'
#                    else:
#                        print(f'\n{"="*80}')
#                        
#                        print(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
#                        logging.debug(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
#                        print(f'  ! No APs with valid position data to update')
#                        logging.debug(f'  ! No APs with valid position data to update')
#                        print(f'{"="*80}')
#                        
#                print(f'\n{"="*80}')
#                
#                print(f'AP POSITION UPDATE COMPLETE')
#                logging.debug(f'AP POSITION UPDATE COMPLETE')
#                print(f'{"="*80}')
#                
#            else:
#                print('\nNo devices with valid position data to update')
#                logging.debug('No devices with valid position data to update')
##XXXXXXXXXXXXXXXXXXXXX   
#
#
##########################################            
#            # Assign devices to new sites
#            print('\n' + '='*80)
#            
#            print('ASSIGNING DEVICES TO NEW SITES')
#            logging.debug('ASSIGNING DEVICES TO NEW SITES')
#            print('='*80)
#            
#            # Group devices by New Floor ID (site)
#            devices_to_assign = {}
#            for device_row in results:
#                site_id = device_row.get('New Floor ID', '')
#                device_uuid = device_row.get('Device UUID', '')
#                
#                # Only include devices with valid site IDs and UUIDs
#                if (site_id and 
#                    not site_id.startswith('ERROR') and 
#                    device_uuid and 
#                    not device_uuid.startswith('ERROR')):
#                    
#                    if site_id not in devices_to_assign:
#                        devices_to_assign[site_id] = []
#                    devices_to_assign[site_id].append(device_row)
#            
#            if devices_to_assign:
#                print(f'\nFound {sum(len(v) for v in devices_to_assign.values())} device(s) ready to assign to {len(devices_to_assign)} site(s)')
#                logging.debug(f'Found {sum(len(v) for v in devices_to_assign.values())} device(s) ready to assign to {len(devices_to_assign)} site(s)')
#                
#                site_num = 0
#                
#                for site_id, device_list in devices_to_assign.items():
#                    site_num += 1
#                    site_name = device_list[0].get('New Floor', 'Unknown')
#                    
#                    print(f'\n{"="*80}')
#                    
#                    print(f'SITE GROUP {site_num}/{len(devices_to_assign)}: {site_name}')
#                    logging.debug(f'SITE GROUP {site_num}/{len(devices_to_assign)}: {site_name}')
#                    print(f'Site ID: {site_id}')
#                    logging.debug(f'Site ID: {site_id}')
#                    print(f'Devices to assign: {len(device_list)}')
#                    logging.debug(f'Devices to assign: {len(device_list)}')
#                    print(f'{"="*80}')
#                    
#                    
#                    # Process in batches of 100 (API limit)
#                    batch_size = 100
#                    for batch_num in range(0, len(device_list), batch_size):
#                        batch = device_list[batch_num:batch_num + batch_size]
#                        batch_device_ids = [d.get('Device UUID') for d in batch]
#                        
#                        print(f'\nBatch {batch_num//batch_size + 1}: Assigning {len(batch)} device(s)...')
#                        logging.debug(f'Batch {batch_num//batch_size + 1}: Assigning {len(batch)} device(s)...')
#                        for d in batch:
#                            print(f'  - {d.get("Device Name", "Unknown")} ({d.get("Device UUID")})')
#                            logging.debug(f'  - {d.get("Device Name", "Unknown")} ({d.get("Device UUID")})')
#                        
#                        # Assign devices to site
#                        assign_result = dnac.assign_devices_to_site(
#                            site_id=site_id,
#                            device_ids=batch_device_ids
#                        )
#                        
#                        if assign_result and 'taskId' in assign_result:
#                            task_id = assign_result['taskId']
#                            print(f'  ✓ Assign task created: {task_id}')
#                            logging.debug(f'  [OK] Assign task created: {task_id}')
#                            print(f'  → Monitoring task status...')
#                            logging.debug(f'  -> Monitoring task status...')
#                            
#                            # Poll task status until completion
#                            max_wait = 120  # 2 minutes max wait
#                            poll_interval = 5  # Check every 5 seconds
#                            start_time = time.time()
#                            
#                            task_success = False
#                            while time.time() - start_time < max_wait:
#                                task_info = dnac.get_tasks_by_id(task_id)
#                                
#                                if task_info:
#                                    task_status = task_info.get('status', '').upper()
#                                    
#                                    if task_status == 'SUCCESS':
#                                        print(f'  ✓ Assign completed successfully')
#                                        logging.debug(f'  [OK] Assign completed successfully')
#                                        task_success = True
#                                        # Update all devices in this batch
#                                        for device_row in batch:
#                                            device_row['Assign Status'] = 'Success'
#                                            device_row['Assign Task ID'] = task_id
#                                        break
#                                    elif task_status == 'FAILURE':
#                                        error_msg = task_info.get('failureReason', 'Unknown error')
#                                        print(f'  ✗ Assign failed: {error_msg}')
#                                        logging.debug(f'  [FAIL] Assign failed: {error_msg}')
#                                        # Update all devices in this batch
#                                        for device_row in batch:
#                                            device_row['Assign Status'] = f'Failed: {error_msg}'
#                                            device_row['Assign Task ID'] = task_id
#                                        break
#                                    else:
#                                        print(f'  → Task status: {task_status}')
#                                        logging.debug(f'  -> Task status: {task_status}')
#                                        time.sleep(poll_interval)
#                                else:
#                                    print(f'  ! Warning: Could not retrieve task status')
#                                    logging.debug(f'  ! Warning: Could not retrieve task status')
#                                    time.sleep(poll_interval)
#
#                            # Check if we timed out
#                            if time.time() - start_time >= max_wait:
#                                print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                                logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
#                                for device_row in batch:
#                                    device_row['Assign Status'] = 'Timeout'
#                                    device_row['Assign Task ID'] = task_id
#                        else:
#                            print(f'  ✗ Failed to create assign task')
#                            logging.debug(f'  [FAIL] Failed to create assign task')
#                            for device_row in batch:
#                                device_row['Assign Status'] = 'Failed to create task'
#                                device_row['Assign Task ID'] = 'N/A'
#
#                print(f'\n{"="*80}')
#
#                print(f'ASSIGNMENT COMPLETE')
#                logging.debug(f'ASSIGNMENT COMPLETE')
#                print(f'{"="*80}')
#
#            else:
#                print('\nNo devices ready to assign (missing valid Site IDs or Device UUIDs)')
#                logging.debug('No devices ready to assign (missing valid Site IDs or Device UUIDs)')
#
#            print('='*80)
#
#
################
#
#         
#            print('='*80)
#            
#            # Save updated CSV with UUIDs
#            logging.debug(f'devices_with_uuids: {json.dumps(results, indent=2)}')
#            logging.info(f'\nSaving results to CSV file with UUIDs...')
#            save_devices_with_uuids(results, fieldnames)
#            logging.info(f'\nFinished saving results to CSV file with UUIDs...')
#            
#            # Print comprehensive summary
#            print('\n' + '='*80)
#             
#            print('PROCESSING SUMMARY')
#            logging.debug('PROCESSING SUMMARY')
#            print('='*80)
#            
#            # Device Lookup Statistics
#            total_devices = len(results)
#            uuid_success = sum(1 for r in results if r.get('Get Device Status') == 'Success' or 'Success' in r.get('Get Device Status', ''))
#            uuid_not_found = sum(1 for r in results if r.get('Get Device Status') == 'Not Found')
#            uuid_failed = sum(1 for r in results if r.get('Get Device Status') == 'Failed')
#            
#            print(f'\n1. DEVICE LOOKUP:')
#            logging.debug(f'1. DEVICE LOOKUP:')
#            print(f'   Total devices processed: {total_devices}')
#            logging.debug(f'   Total devices processed: {total_devices}')
#            print(f'   ✓ UUIDs retrieved: {uuid_success}')
#            logging.debug(f'   [OK] UUIDs retrieved: {uuid_success}')
#            print(f'   ✗ Not found: {uuid_not_found}')
#            logging.debug(f'   [FAIL] Not found: {uuid_not_found}')
#            print(f'   ✗ Failed: {uuid_failed}')
#            logging.debug(f'   [FAIL] Failed: {uuid_failed}')
#            
#            # Site ID Lookup Statistics
#            site_success = sum(1 for r in results if 'Success' in r.get('Get Site Status', ''))
#            site_not_found = sum(1 for r in results if r.get('Get Site Status') == 'Not Found')
#            site_failed = sum(1 for r in results if r.get('Get Site Status') == 'Failed')
#            
#            print(f'\n2. SITE ID LOOKUP:')
#            logging.debug(f'2. SITE ID LOOKUP:')
#            print(f'   ✓ Site IDs retrieved: {site_success}')
#            logging.debug(f'   [OK] Site IDs retrieved: {site_success}')
#            print(f'   ✗ Not found: {site_not_found}')
#            logging.debug(f'   [FAIL] Not found: {site_not_found}')
#            print(f'   ✗ Failed: {site_failed}')
#            logging.debug(f'   [FAIL] Failed: {site_failed}')
#            
#            # Unassignment Statistics
#            unassign_attempted = sum(1 for r in results if r.get('Unassign Status'))
#            unassign_success = sum(1 for r in results if r.get('Unassign Status') == 'Success')
#            unassign_timeout = sum(1 for r in results if r.get('Unassign Status') == 'Timeout')
#            unassign_failed = sum(1 for r in results if r.get('Unassign Status', '').startswith('Failed'))
#            
#            print(f'\n3. DEVICE UNASSIGNMENT:')
#            logging.debug(f'3. DEVICE UNASSIGNMENT:')
#            print(f'   Devices with current assignment: {unassign_attempted}')
#            logging.debug(f'   Devices with current assignment: {unassign_attempted}')
#            print(f'   ✓ Successfully unassigned: {unassign_success}')
#            logging.debug(f'   [OK] Successfully unassigned: {unassign_success}')
#            print(f'   ⏱ Timeout: {unassign_timeout}')
#            logging.debug(f'   [TIMEOUT] Timeout: {unassign_timeout}')
#            print(f'   ✗ Failed: {unassign_failed}')
#            logging.debug(f'   [FAIL] Failed: {unassign_failed}')
#            
#            # Assignment Statistics
#            assign_attempted = sum(1 for r in results if r.get('Assign Status'))
#            assign_success = sum(1 for r in results if r.get('Assign Status') == 'Success')
#            assign_timeout = sum(1 for r in results if r.get('Assign Status') == 'Timeout')
#            assign_failed = sum(1 for r in results if r.get('Assign Status', '').startswith('Failed'))
#            
#            print(f'\n4. DEVICE ASSIGNMENT:')
#            logging.debug(f'4. DEVICE ASSIGNMENT:')
#            print(f'   Devices ready for assignment: {assign_attempted}')
#            logging.debug(f'   Devices ready for assignment: {assign_attempted}')
#            print(f'   ✓ Successfully assigned: {assign_success}')
#            logging.debug(f'   [OK] Successfully assigned: {assign_success}')
#            print(f'   ⏱ Timeout: {assign_timeout}')
#            logging.debug(f'   [TIMEOUT] Timeout: {assign_timeout}')
#            print(f'   ✗ Failed: {assign_failed}')
#            logging.debug(f'   [FAIL] Failed: {assign_failed}')
#            
#            # AP Position Retrieval Statistics
#            ap_position_retrieved = sum(1 for r in results if r.get('AP Position Status') == 'Retrieved')
#            ap_position_not_found = sum(1 for r in results if r.get('AP Position Status') == 'Not Found')
#            ap_position_no_data = sum(1 for r in results if r.get('AP Position Status') == 'No Data')
#            ap_position_error = sum(1 for r in results if r.get('AP Position Status') == 'API Error')
#            
#            print(f'\n5. AP POSITION RETRIEVAL:')
#            logging.debug(f'5. AP POSITION RETRIEVAL:')
#            print(f'   ✓ Positions retrieved: {ap_position_retrieved}')
#            logging.debug(f'   [OK] Positions retrieved: {ap_position_retrieved}')
#            print(f'   ✗ Not found on floor: {ap_position_not_found}')
#            logging.debug(f'   [FAIL] Not found on floor: {ap_position_not_found}')
#            print(f'   ! No data available: {ap_position_no_data}')
#            logging.debug(f'   ! No data available: {ap_position_no_data}')
#            print(f'   ✗ API error: {ap_position_error}')
#            logging.debug(f'   [FAIL] API error: {ap_position_error}')
#            
#            # Planned AP Addition Statistics
#            planned_ap_attempted = sum(1 for r in results if r.get('Planned AP Add Status'))
#            planned_ap_success = sum(1 for r in results if 'Success' in r.get('Planned AP Add Status', ''))
#            planned_ap_timeout = sum(1 for r in results if r.get('Planned AP Add Status') == 'Timeout')
#            planned_ap_failed = sum(1 for r in results if r.get('Planned AP Add Status', '').startswith('Failed'))
#            
#            print(f'\n6. PLANNED AP ADDITION:')
#            logging.debug(f'6. PLANNED AP ADDITION:')
#            print(f'   APs to add as planned APs: {planned_ap_attempted}')
#            logging.debug(f'   APs to add as planned APs: {planned_ap_attempted}')
#            print(f'   ✓ Successfully added: {planned_ap_success}')
#            logging.debug(f'   [OK] Successfully added: {planned_ap_success}')
#            print(f'   ⏱ Timeout: {planned_ap_timeout}')
#            logging.debug(f'   [TIMEOUT] Timeout: {planned_ap_timeout}')
#            print(f'   ✗ Failed: {planned_ap_failed}')
#            logging.debug(f'   [FAIL] Failed: {planned_ap_failed}')
#            
#            # Overall Status
#            fully_successful = sum(1 for r in results if 
#                                  r.get('Get Device Status') == 'Success' and
#                                  'Success' in r.get('Get Site Status', '') and
#                                  r.get('Assign Status') == 'Success' and
#                                  'Success' in r.get('Planned AP Add Status', ''))
#            
#            print(f'\n7. OVERALL:')
#            logging.debug(f'7. OVERALL:')
#            print(f'   ✓ Fully completed (all steps): {fully_successful}/{total_devices}')
#            logging.debug(f'   [OK] Fully completed (all steps): {fully_successful}/{total_devices}')
#            print(f'   Success rate: {(fully_successful/total_devices*100):.1f}%' if total_devices > 0 else '   Success rate: N/A')
#            logging.debug(f'   Success rate: {(fully_successful/total_devices*100):.1f}%' if total_devices > 0 else '   Success rate: N/A')
#            
#            print('='*80)
#
#        return results
#            
#    except Exception as e:
#        print(f'Error processing CSV file: {e}')
#        logging.debug(f'Error processing CSV file: {e}')
#        import traceback
#        traceback.print_exc()
#        
#def save_devices_with_uuids(results, original_fieldnames):
#    if not results:
#        return
#    
#    #timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
#    #filename = f'devices_with_uuids_{timestamp}.csv'
#    filename = f'devices_with_result.csv'
#    
#    try:
#        # Add new columns at the beginning
#        new_fieldnames = ['Device UUID', 'Device IP', 'Current Device Location', 'Get Device Status', 
#                         'MAC Address', 'Current AP Position and Radios', 'New Floor ID', 'Get Site Status', 'Unassign Status', 'Unassign Task ID',
#                         'Assign Status', 'Assign Task ID', 'AP Position', 'AP Radios', 
#                         'AP Position Status', 'Planned AP Add Status', 'Planned AP Add Task ID'] + list(original_fieldnames)
#        
#        with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
#            writer = csv.DictWriter(csvfile, fieldnames=new_fieldnames, extrasaction='ignore')
#            writer.writeheader()
#            
#            for result in results:
#                writer.writerow(result)
#        
#        print(f'\nUpdated CSV saved to: {filename}')
#        logging.debug(f'Updated CSV saved to: {filename}')
#        print(f'New columns added: "Device UUID", "Device IP", "Current Device Location", "Get Device Status", "MAC Address", "Current AP Position and Radios", "New Floor ID", "Get Site Status", "Unassign Status", "Unassign Task ID", "Assign Status", "Assign Task ID", "AP Position", "AP Radios", "AP Position Status", "Planned AP Add Status", "Planned AP Add Task ID"')
#        logging.debug(f'New columns added: "Device UUID", "Device IP", "Current Device Location", "Get Device Status", "MAC Address", "Current AP Position and Radios", "New Floor ID", "Get Site Status", "Unassign Status", "Unassign Task ID", "Assign Status", "Assign Task ID", "AP Position", "AP Radios", "AP Position Status", "Planned AP Add Status", "Planned AP Add Task ID"')
#        
#    except Exception as e:
#        print(f'Error saving results: {e}')
#        logging.debug(f'Error saving results: {e}')
#        import traceback
#        traceback.print_exc()

if __name__ == '__main__':
    main()
