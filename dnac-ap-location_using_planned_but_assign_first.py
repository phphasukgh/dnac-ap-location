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


def _log_program_end():
    logging.info('Program ended')


def main():
    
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
        choices=['move_ap_location'],
        help=(
            'Operation mode: '
            'move_ap_location - Move AP location to new site/floor or current site/floor with updated X/Y coordinates'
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

    all_clients_data = []

    # Initialize DNA Center connection
    dnac = rest_api_lib(dnac_ip, dnac_port, username, password)

    # Read supported access points data and save locally
    map_supported_ap_data = dnac.get_map_supported_access_points()
    if map_supported_ap_data is None:
        map_supported_ap_data = []
    try:
        with open('map_supported_ap_data.json', 'w', encoding='utf-8') as json_file:
            json.dump(map_supported_ap_data, json_file, indent=2)
        logging.info('Saved map supported AP data to map_supported_ap_data.json')
    except Exception as e:
        logging.error(f'Error saving map_supported_ap_data.json: {e}', exc_info=True)
    
    # Read CSV file and get UUIDs
    print(f'\nReading device names from CSV file: {args.file}')
    logging.debug(f'Reading device names from CSV file: {args.file}')
    if args.option == 'move_ap_location':
        print('Operation Mode: Move AP to New Map after Location Change\n')
        logging.debug('Operation Mode: Move AP to New Map after Location Change')
        result_data = move_ap_location_from_csv(dnac, args.file, map_supported_ap_data)

def normalize_band_value(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return str(value)

def resolve_antenna_name_from_supported_data(ap_type, band, supported_ap_items):
    resolution = {
        'name': None,
        'candidates': [],
        'requires_csv_update': False
    }

    if not ap_type:
        return resolution

    band_key = normalize_band_value(band)
    matched_ap = None
    for ap_item in supported_ap_items:
        if str(ap_item.get('apType')).strip().lower() == str(ap_type).strip().lower():
            matched_ap = ap_item
            break
    logging.debug(f'Matched AP for AP Type: {ap_type} -> {matched_ap}')
    if not matched_ap:
        logging.debug(f'No map supported AP entry found for AP Type: {ap_type}')
        return resolution

    patterns = matched_ap.get('attennaPatterns') or matched_ap.get('antennaPatterns') or []
    matched_pattern = None
    for pattern in patterns:
        pattern_band = pattern.get('band')
        if pattern_band is None:
            pattern_bands = pattern.get('bands', []) or []
            pattern_band = pattern_bands[0] if pattern_bands else None

        if pattern_band is None:
            continue

        if normalize_band_value(pattern_band) == band_key:
            matched_pattern = pattern
            break

    if not matched_pattern:
        logging.debug(f'No antenna pattern found for AP Type: {ap_type}, band: {band}')
        return resolution

    names = matched_pattern.get('names', []) or []
    if len(names) == 1:
        resolution['name'] = names[0]
        return resolution

    if len(names) > 1:
        resolution['candidates'] = names
        resolution['requires_csv_update'] = True

    return resolution

def move_ap_location_from_csv(dnac, csv_file, map_supported_ap_data):
    '''
    Process AP location changes by moving APs to new maps/floors with updated positions.
    
    Operations performed:
    1. Read CSV and lookup device UUIDs and site IDs from DNA Center
    2. Unassign devices from current sites (if assigned)
    3. Assign devices to new sites/floors (batched, max 100 per request)
    4. Retrieve current AP positions from new floors
    5. Update AP positions with new X/Y coordinates from CSV (batched, max 100 per request)
    6. Save results with comprehensive status tracking
    
    Required CSV columns:
    - Device Name: AP hostname in DNA Center
    - New Floor: Target floor location path (e.g., Global/Site/Building/Floor1)
    - New X: New X coordinate for AP position (optional)
    - New Y: New Y coordinate for AP position (optional)
    
    Output CSV includes: Device UUID, Device IP, Current Location, Site IDs, 
    Unassign/Assign/Position Update status and task IDs for all operations.
    '''
    results = []
    
    try:
        with open(csv_file, 'r', encoding='utf-8-sig') as file:
            reader = csv.DictReader(file)
            fieldnames = reader.fieldnames or []
            
            # Validate required columns
            if 'Device Name' not in fieldnames:
                print(f'Error: CSV file must contain "Device Name" column')
                logging.debug(f'Error: CSV file must contain "Device Name" column')
                print(f'Found columns: {", ".join(fieldnames)}')
                logging.debug(f'Found columns: {", ".join(fieldnames)}')
                return
            
            if 'New Floor' not in fieldnames:
                print(f'Error: CSV file must contain "New Floor" column')
                logging.debug(f'Error: CSV file must contain "New Floor" column')
                print(f'Found columns: {", ".join(fieldnames)}')
                logging.debug(f'Found columns: {", ".join(fieldnames)}')
                return
            
            rows = list(reader)
            total_rows = len(rows)
            
            if total_rows == 0:
                print('No devices found in CSV file.')
                logging.debug('No devices found in CSV file.')
                return
            
            print(f'\nFound {total_rows} device(s) to process\n')
            logging.debug(f'Found {total_rows} device(s) to process')
            print('Fetching device UUIDs from DNA Center...')
            logging.debug('Fetching device UUIDs from DNA Center...')
            print('='*80)
            
            # Cache for site IDs to avoid duplicate queries
            site_id_cache = {}
            
            for i, row in enumerate(rows, 1):
                device_name = row.get('Device Name', '').strip()
                new_floor = row.get('New Floor', '').strip()
                
                if not device_name:
                    print(f'[{i}/{total_rows}] Row {i}: Skipping - missing device name')
                    logging.debug(f'[{i}/{total_rows}] Row {i}: Skipping - missing device name')
                    row['Device UUID'] = 'ERROR: Missing Device UUID'
                    row['Get Device Status'] = 'Failed'
                    row['New Floor ID'] = 'ERROR: Missing Floor ID'
                    row['Get Site Status'] = 'Failed'
                    results.append(row)
                    continue
                
                if not new_floor:
                    print(f'[{i}/{total_rows}] Row {i}: Skipping - missing new floor')
                    logging.debug(f'[{i}/{total_rows}] Row {i}: Skipping - missing new floor')
                    row['Device UUID'] = 'ERROR: Missing Device UUID'
                    row['Get Device Status'] = 'Failed'
                    row['New Floor ID'] = 'ERROR: Missing new floor'
                    row['Get Site Status'] = 'Failed'
                    results.append(row)
                    continue
                
                print(f'[{i}/{total_rows}] Processing: {device_name} -> {new_floor}')
                logging.debug(f'[{i}/{total_rows}] Processing: {device_name} -> {new_floor}')
                
                # Query DNAC for device by name using get_device_detail
                device_detail = dnac.get_device_detail(identifier="nwDeviceName", searchBy=device_name)
                
                if device_detail is None:
                    # Fallback: query device list by hostname
                    print(f'  ! get_device_detail returned None for "{device_name}", retrying with get_device_list...')
                    logging.debug(f'  ! get_device_detail returned None for "{device_name}", retrying with get_device_list...')
                    device_list_result = dnac.get_device_list(hostname=device_name)
                    if device_list_result and len(device_list_result) > 0:
                        device_detail_fallback = device_list_result[0]
                        device_uuid = device_detail_fallback.get('id', 'None')
                        hostname = device_detail_fallback.get('hostname', device_name)
                        mgmt_ip = device_detail_fallback.get('managementIpAddress', 'N/A')
                        location = device_detail_fallback.get('locationName', 'None')
                        mac_address = device_detail_fallback.get('apEthernetMacAddress', 'N/A')
                        print(f'  ✓ Found (fallback): {hostname} ({mgmt_ip})')
                        logging.debug(f'  [OK] Found (fallback): {hostname} ({mgmt_ip})')
                        print(f'  ✓ UUID: {device_uuid}')
                        logging.debug(f'  [OK] UUID: {device_uuid}')
                        print(f'  ✓ MAC Address: {mac_address}')
                        logging.debug(f'  [OK] MAC Address: {mac_address}')
                        row['MAC Address'] = mac_address
                        row['Device UUID'] = device_uuid
                        row['Device IP'] = mgmt_ip
                        row['Current Device Location'] = location
                        row['Get Device Status'] = 'Success'

                        # Query Current AP Position and Radios object using current floor and hostname
                        row['Current AP Position and Radios'] = {}
                        if location and location not in ['None', 'N/A', ''] and hostname and hostname not in ['N/A', '']:
                            floor_id = dnac.get_siteid_by_name(site_name=location)
                            if floor_id:
                                row['Current Device Location ID'] = floor_id
                                existing_ap_location = dnac.get_access_points_positions(
                                    floor_id=floor_id,
                                    name=hostname
                                )
                                if existing_ap_location is not None:
                                    ap_data = existing_ap_location[0] if isinstance(existing_ap_location, list) and len(existing_ap_location) > 0 else existing_ap_location
                                    # Remove unwanted attributes
                                    if isinstance(ap_data, dict):
                                        ap_data.pop('id', None)
                                        ap_data.pop('name', None)
                                        ap_data.pop('macAddress', None)
                                        ap_data.pop('model', None)
                                    row['Current AP Position and Radios'] = ap_data
                    else:
                        print(f'  ✗ API Error or Not Found - Device "{device_name}" not found in DNA Center')
                        logging.debug(f'  [FAIL] API Error or Not Found - Device "{device_name}" not found in DNA Center')
                        row['Device UUID'] = 'ERROR: Device UUID not found or API query failed'
                        row['Get Device Status'] = 'Not Found'
                else:
                    # Extract device information from device_detail response
                    device_uuid = device_detail.get('nwDeviceId', 'None')
                    hostname = device_detail.get('nwDeviceName', device_name)
                    mgmt_ip = device_detail.get('managementIpAddr', 'N/A')
                    location = device_detail.get('location', 'None')
                    mac_address = device_detail.get('ethernetMac', 'N/A')
                    print(f'  ✓ Found: {hostname} ({mgmt_ip})')
                    logging.debug(f'  [OK] Found: {hostname} ({mgmt_ip})')
                    print(f'  ✓ UUID: {device_uuid}')
                    logging.debug(f'  [OK] UUID: {device_uuid}')
                    print(f'  ✓ MAC Address: {mac_address}')
                    logging.debug(f'  [OK] MAC Address: {mac_address}')
                    row['MAC Address'] = mac_address
                    row['Device UUID'] = device_uuid
                    row['Device IP'] = mgmt_ip
                    row['Current Device Location'] = location
                    row['Get Device Status'] = 'Success'

                    # Query Current AP position and radios object using current floor and hostname
                    row['Current AP Position and Radios'] = {}
                    if location and location not in ['None', 'N/A', ''] and hostname and hostname not in ['N/A', '']:
                        floor_id = dnac.get_siteid_by_name(site_name=location)
                        if floor_id:
                            row['Current Device Location ID'] = floor_id
                            existing_ap_location = dnac.get_access_points_positions(
                                floor_id=floor_id,
                                name=hostname
                            )
                            if existing_ap_location is not None:
                                ap_data = existing_ap_location[0] if isinstance(existing_ap_location, list) and len(existing_ap_location) > 0 else existing_ap_location
                                # Remove unwanted attributes
                                if isinstance(ap_data, dict):
                                    ap_data.pop('id', None)
                                    ap_data.pop('name', None)
                                    ap_data.pop('macAddress', None)
                                    ap_data.pop('model', None)
                                row['Current AP Position and Radios'] = ap_data
                
                # Get site ID for new floor location (use cache if available)
                if new_floor in site_id_cache:
                    site_id = site_id_cache[new_floor]
                    print(f'  → Using cached Site ID for: {new_floor}')
                    logging.debug(f'  -> Using cached Site ID for: {new_floor}')
                    print(f'  ✓ Site ID: {site_id}')
                    logging.debug(f'  [OK] Site ID: {site_id}')
                    row['New Floor ID'] = site_id
                    row['Get Site Status'] = 'Success (Cached)'
                else:
                    print(f'  → Fetching Site ID for: {new_floor}')
                    logging.debug(f'  -> Fetching Site ID for: {new_floor}')
                    site_id = dnac.get_siteid_by_name(site_name=new_floor)
                    
                    if site_id:
                        print(f'  ✓ Site ID: {site_id}')
                        logging.debug(f'  [OK] Site ID: {site_id}')
                        site_id_cache[new_floor] = site_id  # Cache for future use
                        row['New Floor ID'] = site_id
                        row['Get Site Status'] = 'Success'
                    else:
                        print(f'  ✗ Site Not Found - "{new_floor}" not found in DNA Center')
                        logging.debug(f'  [FAIL] Site Not Found - "{new_floor}" not found in DNA Center')
                        row['New Floor ID'] = 'ERROR: Site not found'
                        row['Get Site Status'] = 'Not Found'
                
                results.append(row)
            
            print('='*80)
            
            # Unassign devices from current site if they have a location
            print('\n' + '='*80)
             
            print('UNASSIGNING DEVICES FROM CURRENT SITES')
            logging.debug('UNASSIGNING DEVICES FROM CURRENT SITES')
            print('='*80)
            
            devices_to_unassign = [r for r in results if r.get('Current Device Location') and 
                                   r.get('Current Device Location') not in ['None', 'N/A', ''] and
                                   r.get('Device UUID') and 
                                   not r.get('Device UUID', '').startswith('ERROR')]
            
            if devices_to_unassign:
                unassign_floor_ap_map = {}
                print(f'\nFound {len(devices_to_unassign)} device(s) with current site assignment')
                logging.debug(f'Found {len(devices_to_unassign)} device(s) with current site assignment')
                
                for i, device_row in enumerate(devices_to_unassign, 1):
                    device_uuid = device_row.get('Device UUID')
                    device_name = device_row.get('Device Name', 'Unknown')
                    current_location = device_row.get('Current Device Location')
                    current_location_id = device_row.get('Current Device Location ID')

                    if current_location_id and current_location_id not in ['None', 'N/A', '']:
                        if current_location_id not in unassign_floor_ap_map:
                            unassign_floor_ap_map[current_location_id] = []
                        unassign_floor_ap_map[current_location_id].append(device_name)
                    
                    print(f'\n[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
                    logging.debug(f'[{i}/{len(devices_to_unassign)}] Unassigning: {device_name}')
                    print(f'  Current Location: {current_location}')
                    logging.debug(f'  Current Location: {current_location}')
                    print(f'  Current Location ID: {current_location_id}')
                    logging.debug(f'  Current Location ID: {current_location_id}')
                    print(f'  Device UUID: {device_uuid}')
                    logging.debug(f'  Device UUID: {device_uuid}')
                    
                    # Unassign device from site
                    unassign_result = dnac.unassign_device_from_site(device_ids=[device_uuid])
                    
                    if unassign_result and 'taskId' in unassign_result:
                        task_id = unassign_result['taskId']
                        print(f'  ✓ Unassign task created: {task_id}')
                        logging.debug(f'  [OK] Unassign task created: {task_id}')
                        print(f'  → Monitoring task status...')
                        logging.debug(f'  -> Monitoring task status...')
                        
                        # Poll task status until completion
                        max_wait = 120  # 2 minutes max wait
                        poll_interval = 5  # Check every 5 seconds
                        start_time = time.time()
                        
                        while time.time() - start_time < max_wait:
                            task_info = dnac.get_tasks_by_id(task_id)
                            
                            if task_info:
                                task_status = task_info.get('status', '').upper()
                                
                                if task_status == 'SUCCESS':
                                    print(f'  ✓ Unassign completed successfully')
                                    logging.debug(f'  [OK] Unassign completed successfully')
                                    device_row['Unassign Status'] = 'Success'
                                    device_row['Unassign Task ID'] = task_id
                                    break
                                elif task_status == 'FAILURE':
                                    error_msg = task_info.get('failureReason', 'Unknown error')
                                    print(f'  ✗ Unassign failed: {error_msg}')
                                    logging.debug(f'  [FAIL] Unassign failed: {error_msg}')
                                    device_row['Unassign Status'] = f'Failed: {error_msg}'
                                    device_row['Unassign Task ID'] = task_id
                                    break
                                else:
                                    print(f'  → Task status: {task_status}')
                                    logging.debug(f'  -> Task status: {task_status}')
                                    time.sleep(poll_interval)
                            else:
                                print(f'  ! Warning: Could not retrieve task status')
                                logging.debug(f'  ! Warning: Could not retrieve task status')
                                time.sleep(poll_interval)
                        
                        # Check if we timed out
                        if time.time() - start_time >= max_wait:
                            print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                            logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                            device_row['Unassign Status'] = 'Timeout'
                            device_row['Unassign Task ID'] = task_id
                    else:
                        print(f'  ✗ Failed to create unassign task')
                        logging.debug(f'  [FAIL] Failed to create unassign task')
                        device_row['Unassign Status'] = 'Failed to create task'
                        device_row['Unassign Task ID'] = 'N/A'

                # Get planned AP data for each floor involved in unassignment
                logging.debug(f'Retrieving planned AP data for unassign floors: {list(unassign_floor_ap_map.keys())}')
                unassign_floor_planned_ap_data = {}
                if unassign_floor_ap_map:
                    print('\nRetrieving planned AP data for unassign floors...')
                    logging.debug('Retrieving planned AP data for unassign floors...')
                    for floor_id in unassign_floor_ap_map:
                        planned_ap_data = dnac.get_planned_access_points_for_floor(floor_id)
                        unassign_floor_planned_ap_data[floor_id] = planned_ap_data
                        print(f'  - Floor ID {floor_id}: planned AP data retrieved')
                        logging.debug(f'  - Floor ID {floor_id}: planned AP data retrieved')

                        # Remove planned AP entries that match devices being unassigned from this floor
                        if isinstance(unassign_floor_planned_ap_data[floor_id], list):
                            for item in unassign_floor_planned_ap_data[floor_id]:
                                attributes = item.get('attributes', {}) if isinstance(item, dict) else {}
                                planned_ap_name = attributes.get('name')
                                planned_access_point_uuid = attributes.get('instanceUuid')

                                if (
                                    planned_ap_name in unassign_floor_ap_map[floor_id]
                                    and planned_access_point_uuid
                                ):
                                    delete_planned_ap_task_id = dnac.delete_planned_access_point_for_floor(
                                        floor_id=floor_id,
                                        planned_access_point_uuid=planned_access_point_uuid
                                    )
                                    print(
                                        f'    - Deleted planned AP: {planned_ap_name} '
                                        f'(instanceUuid: {planned_access_point_uuid}, taskId: {delete_planned_ap_task_id})'
                                    )
                                    logging.debug(
                                        f'Deleted planned AP: {planned_ap_name}, floorId: {floor_id}, '
                                        f'instanceUuid: {planned_access_point_uuid}, taskId: {delete_planned_ap_task_id}'
                                    )

                                    if delete_planned_ap_task_id:
                                        print('      -> Monitoring delete planned AP task status...')
                                        logging.debug('      -> Monitoring delete planned AP task status...')

                                        max_wait = 120  # 2 minutes max wait
                                        poll_interval = 5  # Check every 5 seconds
                                        start_time = time.time()

                                        while time.time() - start_time < max_wait:
                                            delete_task_info = dnac.get_tasks_by_id(delete_planned_ap_task_id)

                                            if delete_task_info:
                                                delete_task_status = delete_task_info.get('status', '').upper()

                                                if delete_task_status == 'SUCCESS':
                                                    print(
                                                        f'      ✓ Delete planned AP completed successfully '
                                                        f'(taskId: {delete_planned_ap_task_id})'
                                                    )
                                                    logging.debug(
                                                        f'      [OK] Delete planned AP completed successfully '
                                                        f'(taskId: {delete_planned_ap_task_id})'
                                                    )
                                                    break
                                                elif delete_task_status == 'FAILURE':
                                                    delete_error_msg = delete_task_info.get('failureReason', 'Unknown error')
                                                    print(
                                                        f'      ✗ Delete planned AP failed: {delete_error_msg} '
                                                        f'(taskId: {delete_planned_ap_task_id})'
                                                    )
                                                    logging.debug(
                                                        f'      [FAIL] Delete planned AP failed: {delete_error_msg} '
                                                        f'(taskId: {delete_planned_ap_task_id})'
                                                    )
                                                    break
                                                else:
                                                    print(f'      -> Task status: {delete_task_status}')
                                                    logging.debug(f'      -> Task status: {delete_task_status}')
                                                    time.sleep(poll_interval)
                                            else:
                                                print('      ! Warning: Could not retrieve delete task status')
                                                logging.debug('      ! Warning: Could not retrieve delete task status')
                                                time.sleep(poll_interval)

                                        if time.time() - start_time >= max_wait:
                                            print(
                                                f'      ! Timeout: Delete task did not complete within {max_wait} seconds '
                                                f'(taskId: {delete_planned_ap_task_id})'
                                            )
                                            logging.debug(
                                                f'      ! Timeout: Delete task did not complete within {max_wait} seconds '
                                                f'(taskId: {delete_planned_ap_task_id})'
                                            )
                                    else:
                                        print(
                                            f'      ! Warning: delete taskId not returned for planned AP '
                                            f'{planned_ap_name} (instanceUuid: {planned_access_point_uuid})'
                                        )
                                        logging.debug(
                                            f'      ! Warning: delete taskId not returned for planned AP '
                                            f'{planned_ap_name} (instanceUuid: {planned_access_point_uuid})'
                                        )
                                else:
                                    print(f'    - No matching planned AP found for deletion on floor ID {floor_id}')
                                    logging.debug(f'    - No matching planned AP found for deletion on floor ID {floor_id}')
                        else:
                            print(f'  ! Warning: No planned AP data returned for floor ID {floor_id}')
                            logging.debug(f'  ! Warning: No planned AP data returned for floor ID {floor_id}')
            else:
                unassign_floor_planned_ap_data = {}
                print('\nNo devices found with current site assignments to unassign')
                logging.debug('No devices found with current site assignments to unassign')
            
            print('='*80)
            
            # Assign devices to new sites
            print('\n' + '='*80)
            
            print('ASSIGNING DEVICES TO NEW SITES')
            logging.debug('ASSIGNING DEVICES TO NEW SITES')
            print('='*80)
            
            # Group devices by New Floor ID (site)
            devices_to_assign = {}
            for device_row in results:
                site_id = device_row.get('New Floor ID', '')
                device_uuid = device_row.get('Device UUID', '')
                
                # Only include devices with valid site IDs and UUIDs
                if (site_id and 
                    not site_id.startswith('ERROR') and 
                    device_uuid and 
                    not device_uuid.startswith('ERROR')):
                    
                    if site_id not in devices_to_assign:
                        devices_to_assign[site_id] = []
                    devices_to_assign[site_id].append(device_row)
            
            if devices_to_assign:
                print(f'\nFound {sum(len(v) for v in devices_to_assign.values())} device(s) ready to assign to {len(devices_to_assign)} site(s)')
                logging.debug(f'Found {sum(len(v) for v in devices_to_assign.values())} device(s) ready to assign to {len(devices_to_assign)} site(s)')
                
                site_num = 0
                
                for site_id, device_list in devices_to_assign.items():
                    site_num += 1
                    site_name = device_list[0].get('New Floor', 'Unknown')
                    
                    print(f'\n{"="*80}')
                    
                    print(f'SITE GROUP {site_num}/{len(devices_to_assign)}: {site_name}')
                    logging.debug(f'SITE GROUP {site_num}/{len(devices_to_assign)}: {site_name}')
                    print(f'Site ID: {site_id}')
                    logging.debug(f'Site ID: {site_id}')
                    print(f'Devices to assign: {len(device_list)}')
                    logging.debug(f'Devices to assign: {len(device_list)}')
                    print(f'{"="*80}')
                    
                    
                    # Process in batches of 100 (API limit)
                    batch_size = 100
                    for batch_num in range(0, len(device_list), batch_size):
                        batch = device_list[batch_num:batch_num + batch_size]
                        batch_device_ids = [d.get('Device UUID') for d in batch]
                        
                        print(f'\nBatch {batch_num//batch_size + 1}: Assigning {len(batch)} device(s)...')
                        logging.debug(f'Batch {batch_num//batch_size + 1}: Assigning {len(batch)} device(s)...')
                        for d in batch:
                            print(f'  - {d.get("Device Name", "Unknown")} ({d.get("Device UUID")})')
                            logging.debug(f'  - {d.get("Device Name", "Unknown")} ({d.get("Device UUID")})')
                        
                        # Assign devices to site
                        assign_result = dnac.assign_devices_to_site(
                            site_id=site_id,
                            device_ids=batch_device_ids
                        )
                        
                        if assign_result and 'taskId' in assign_result:
                            task_id = assign_result['taskId']
                            print(f'  ✓ Assign task created: {task_id}')
                            logging.debug(f'  [OK] Assign task created: {task_id}')
                            print(f'  → Monitoring task status...')
                            logging.debug(f'  -> Monitoring task status...')
                            
                            # Poll task status until completion
                            max_wait = 120  # 2 minutes max wait
                            poll_interval = 5  # Check every 5 seconds
                            start_time = time.time()
                            
                            task_success = False
                            while time.time() - start_time < max_wait:
                                task_info = dnac.get_tasks_by_id(task_id)
                                
                                if task_info:
                                    task_status = task_info.get('status', '').upper()
                                    
                                    if task_status == 'SUCCESS':
                                        print(f'  ✓ Assign completed successfully')
                                        logging.debug(f'  [OK] Assign completed successfully')
                                        task_success = True
                                        # Update all devices in this batch
                                        for device_row in batch:
                                            device_row['Assign Status'] = 'Success'
                                            device_row['Assign Task ID'] = task_id
                                        break
                                    elif task_status == 'FAILURE':
                                        error_msg = task_info.get('failureReason', 'Unknown error')
                                        print(f'  ✗ Assign failed: {error_msg}')
                                        logging.debug(f'  [FAIL] Assign failed: {error_msg}')
                                        # Update all devices in this batch
                                        for device_row in batch:
                                            device_row['Assign Status'] = f'Failed: {error_msg}'
                                            device_row['Assign Task ID'] = task_id
                                        break
                                    else:
                                        print(f'  → Task status: {task_status}')
                                        logging.debug(f'  -> Task status: {task_status}')
                                        time.sleep(poll_interval)
                                else:
                                    print(f'  ! Warning: Could not retrieve task status')
                                    logging.debug(f'  ! Warning: Could not retrieve task status')
                                    time.sleep(poll_interval)

                            # Check if we timed out
                            if time.time() - start_time >= max_wait:
                                print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                                logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                                for device_row in batch:
                                    device_row['Assign Status'] = 'Timeout'
                                    device_row['Assign Task ID'] = task_id
                        else:
                            print(f'  ✗ Failed to create assign task')
                            logging.debug(f'  [FAIL] Failed to create assign task')
                            for device_row in batch:
                                device_row['Assign Status'] = 'Failed to create task'
                                device_row['Assign Task ID'] = 'N/A'

                print(f'\n{"="*80}')

                print(f'ASSIGNMENT COMPLETE')
                logging.debug(f'ASSIGNMENT COMPLETE')
                print(f'{"="*80}')

            else:
                print('\nNo devices ready to assign (missing valid Site IDs or Device UUIDs)')
                logging.debug('No devices ready to assign (missing valid Site IDs or Device UUIDs)')

            print('='*80)

            # Retrieve AP positions for all new sites
            print('\n' + '='*80)

            print('RETRIEVING AP POSITIONS FROM NEW SITES')
            logging.debug('RETRIEVING AP POSITIONS FROM NEW SITES')
            print('='*80)

            # Get unique floor IDs that were successfully assigned
            successfully_assigned_floors = {}
            for device_row in results:
                assign_status = device_row.get('Assign Status', '')
                floor_id = device_row.get('New Floor ID', '')
                floor_name = device_row.get('New Floor', '')
                device_name = device_row.get('Device Name', '')

                # Only get positions for successfully assigned devices
                if (assign_status == 'Success' and
                    floor_id and
                        not floor_id.startswith('ERROR')):

                    if floor_id not in successfully_assigned_floors:
                        successfully_assigned_floors[floor_id] = {
                            'name': floor_name,
                            'devices': []
                        }
                    successfully_assigned_floors[floor_id]['devices'].append(device_row)

            if successfully_assigned_floors:
                print(f'\nRetrieving AP positions for {len(successfully_assigned_floors)} floor(s)')
                logging.debug(f'Retrieving AP positions for {len(successfully_assigned_floors)} floor(s)')

                for floor_id, floor_info in successfully_assigned_floors.items():
                    floor_name = floor_info['name']
                    device_list = floor_info['devices']

                    print(f'\n{"="*80}')

                    print(f'Floor: {floor_name}')
                    logging.debug(f'Floor: {floor_name}')
                    print(f'Floor ID: {floor_id}')
                    logging.debug(f'Floor ID: {floor_id}')
                    print(f'{"="*80}')

                    print(f'  → Fetching AP positions...')
                    logging.debug(f'  -> Fetching AP positions...')
                    ap_positions = dnac.get_access_points_positions(floor_id=floor_id)
                    if ap_positions is not None:
                        if isinstance(ap_positions, list) and len(ap_positions) > 0:
                            print(f'  ✓ Retrieved {len(ap_positions)} AP position(s)')
                            logging.debug(f'  [OK] Retrieved {len(ap_positions)} AP position(s)')

                            # Create a lookup dictionary by device name or MAC address
                            ap_position_map = {}
                            for ap_pos in ap_positions:
                                logging.debug(f'AP Position Data: {ap_pos}')
                                # Try to map by name first
                                ap_name = ap_pos.get('name', '')
                                ap_mac = ap_pos.get('macAddress', '')

                                if ap_name:
                                    ap_position_map[ap_name] = ap_pos
                                if ap_mac:
                                    ap_position_map[ap_mac] = ap_pos

                            # Update device rows with AP position data
                            for device_row in device_list:
                                device_name = device_row.get('Device Name', '')
                                device_uuid = device_row.get('Device UUID', '')

                                # Try to find matching AP position data
                                ap_pos_data = ap_position_map.get(device_name)

                                if ap_pos_data:
                                    print(f'  ✓ Found position for: {device_name}')
                                    logging.debug(f'  [OK] Found position for: {device_name}')
                                    # Store position as dictionary
                                    device_row['AP Position'] = ap_pos_data.get('position', {})
                                    # Store radios as list
                                    device_row['AP Radios'] = ap_pos_data.get('radios', [])
                                    # Store ap type
                                    device_row['AP Type'] = ap_pos_data.get('type', '')
                                    current_ap_radios = []
                                    current_ap_position_radios = device_row.get('Current AP Position and Radios') or {}
                                    if isinstance(current_ap_position_radios, dict):
                                        current_ap_radios = current_ap_position_radios.get('radios', []) or []
                                    logging.debug(f'current_ap_radios: {current_ap_radios}')
                                    current_radios_by_bands = {}
                                    for current_radio in current_ap_radios:
                                        current_bands = current_radio.get('bands', []) or []
                                        current_antenna = current_radio.get('antenna') or current_radio.get('attenna') or {}
                                        current_antenna_name = current_antenna.get('name', '')
                                        if current_bands and current_antenna_name:
                                            current_radios_by_bands[tuple(current_bands)] = current_antenna_name

                                    skip_ap_position_update = False
                                    for radio in device_row['AP Radios']:
                                        logging.debug(f'AP Radio Data: {radio}')
                                        antenna_data = radio.get('antenna') or radio.get('attenna')
                                        if not antenna_data:
                                            antenna_data = {}
                                            radio['antenna'] = antenna_data

                                        logging.debug(f'AP Radio Antenna Data: {antenna_data}')

                                        bands = radio.get('bands', []) or []
                                        if not antenna_data.get('name') and bands:
                                            logging.debug(f'antenna_data.name is empty. Checking Antenna name for AP Radio Bands: {bands}')
                                            matched_name = current_radios_by_bands.get(tuple(bands))
                                            logging.debug(f'Matched Antenna Name: {matched_name}')
                                            if matched_name:
                                                antenna_data['name'] = matched_name
                                                radio['antenna'] = antenna_data
                                                logging.debug(f'AP Radio Antenna Name Backfilled From Current AP Position and Radios: {matched_name}')
                                            else:
                                                ap_type = device_row.get('AP Type', '')
                                                logging.debug(f'resolving antenna name from supported data for AP Type: {ap_type}, Band: {bands[0]}')
                                                resolution = resolve_antenna_name_from_supported_data(ap_type, bands[0], map_supported_ap_data)
                                                supported_antenna_name = resolution.get('name')
                                                if supported_antenna_name:
                                                    antenna_data['name'] = supported_antenna_name
                                                    radio['antenna'] = antenna_data
                                                    logging.debug(f'AP Radio Antenna Name Backfilled From map_supported_ap_data: {supported_antenna_name}')
                                                elif resolution.get('requires_csv_update'):
                                                    candidates = resolution.get('candidates', [])
                                                    print(f'  ! Multiple supported antenna names found for {device_name} (AP Type: {ap_type}, Band: {bands[0]}).')
                                                    print('  ! Please update the CSV with the desired antenna name and run again. Skipping position update for this AP.')
                                                    print(f'  ! Supported antenna names: {", ".join(candidates)}')
                                                    logging.debug(f'Multiple supported antenna names found for {device_name} (AP Type: {ap_type}, Band: {bands[0]}): {candidates}')
                                                    device_row['AP Position Status'] = 'Skipped: Update CSV with antenna name'
                                                    device_row['Planned AP Add Status'] = 'Skipped: Multiple supported antenna names'
                                                    skip_ap_position_update = True
                                                    break
                                    if not skip_ap_position_update:
                                        device_row['AP Position Status'] = 'Retrieved'
                                else:
                                    print(f'  ✗ No position found for: {device_name}')
                                    logging.debug(f'  [FAIL] No position found for: {device_name}')
                                    device_row['AP Position'] = {}
                                    device_row['AP Radios'] = []
                                    device_row['AP Position Status'] = 'Not Found'
                        else:
                            print(f'  ! No AP positions found for this floor')
                            logging.debug(f'  ! No AP positions found for this floor')
                            for device_row in device_list:
                                device_row['AP Position'] = {}
                                device_row['AP Radios'] = []
                                device_row['AP Position Status'] = 'No Data'
                    else:
                        print(f'  ✗ Failed to retrieve AP positions')
                        logging.debug(f'  [FAIL] Failed to retrieve AP positions')
                        for device_row in device_list:
                            device_row['AP Position'] = {}
                            device_row['AP Radios'] = []
                            device_row['AP Position Status'] = 'API Error'
                
                print(f'\n{"="*80}')
                
                print(f'AP POSITION RETRIEVAL COMPLETE')
                logging.debug(f'AP POSITION RETRIEVAL COMPLETE')
                print(f'{"="*80}')
                
            else:
                print('\nNo successfully assigned devices to retrieve AP positions for')
                logging.debug('No successfully assigned devices to retrieve AP positions for')

            print('='*80)

            # Update AP positions for all floors
            print('\n' + '='*80)

            print('UPDATING AP POSITIONS')
            logging.debug('UPDATING AP POSITIONS')
            print('='*80)

            # Group devices by floor_id that have valid position data
            floors_to_update = {}
            for device_row in results:
                ap_position_status = device_row.get('AP Position Status', '')
                floor_id = device_row.get('New Floor ID', '')
                floor_name = device_row.get('New Floor', '')

                # Only include devices with retrieved position data and valid floor IDs
                if (ap_position_status == 'Retrieved' and 
                    floor_id and 
                    not floor_id.startswith('ERROR')):

                    if floor_id not in floors_to_update:
                        floors_to_update[floor_id] = {
                            'name': floor_name,
                            'devices': []
                        }
                    floors_to_update[floor_id]['devices'].append(device_row)
            
            if floors_to_update:
                print(f'\nPreparing to update AP positions for {len(floors_to_update)} floor(s)')
                logging.debug(f'Preparing to update AP positions for {len(floors_to_update)} floor(s)')
                
                floor_num = 0
                
                for floor_id, floor_info in floors_to_update.items():
                    floor_num += 1
                    floor_name = floor_info['name']
                    device_list = floor_info['devices']
                    
                    # Build payload with devices that have position data
                    aps_to_update = []
                    device_map = {}  # Map to track which devices are in which batch
                    
                    for device_row in device_list:
                        ap_position = device_row.get('AP Position')
                        ap_radios = device_row.get('AP Radios')
                        device_uuid = device_row.get('Device UUID', '')
                        device_name = device_row.get('Device Name', '')
                        device_mac = device_row.get('MAC Address', '')
                        new_x = device_row.get('New X', '')
                        new_y = device_row.get('New Y', '')
                        
                        if ap_position and device_uuid:
                            # Update position with new X and Y coordinates from CSV
                            updated_position = ap_position.copy()
                            
                            # Convert new X and Y to float if provided
                            try:
                                if new_x:
                                    updated_position['x'] = float(new_x)
                                if new_y:
                                    updated_position['y'] = float(new_y)
                            except (ValueError, TypeError) as e:
                                logging.warning(f'Invalid X/Y coordinates for {device_name}: X={new_x}, Y={new_y}')
                            
                            ap_update_data = {
                                'name': device_name,
                                'macAddress': device_mac,
                                'type': device_row.get('AP Type', ''),
                                'position': updated_position
                            }

                            # Map radios to planned AP format
                            if ap_radios:
                                ap_radios_updated = []
                                for radio in ap_radios:
                                    antenna = radio.get('antenna') or {}
                                    planned_radio = {
                                        'bands': radio.get('bands', []),
                                        'channel': int(radio.get('channel') or 0),
                                        'txPower': int(radio.get('txPower') or 0),
                                        'antenna': {
                                            'name': antenna.get('name', ''),
                                            'azimuth': float(antenna.get('azimuth', 0)),
                                            'elevation': float(antenna.get('elevation', 0))
                                        }
                                    }
                                    ap_radios_updated.append(planned_radio)
                                logging.debug(f'AP Radios Updated for {device_name}: {ap_radios_updated}')
                                ap_update_data['radios'] = ap_radios_updated

                            aps_to_update.append(ap_update_data)
                            device_map[device_name] = device_row
                    
                    if aps_to_update:
                        print(f'\n{"="*80}')
                        
                        print(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
                        logging.debug(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
                        print(f'Floor ID: {floor_id}')
                        logging.debug(f'Floor ID: {floor_id}')
                        print(f'APs to update: {len(aps_to_update)}')
                        logging.debug(f'APs to update: {len(aps_to_update)}')
                        print(f'{"="*80}')
                        
                        
                        # Process in batches of 100 (API limit)
                        batch_size = 100
                        for batch_num in range(0, len(aps_to_update), batch_size):
                            batch_aps = aps_to_update[batch_num:batch_num + batch_size]
                            
                            print(f'\nBatch {batch_num//batch_size + 1}: Updating {len(batch_aps)} AP(s)...')
                            logging.debug(f'Batch {batch_num//batch_size + 1}: Updating {len(batch_aps)} AP(s)...')
                            for ap_data in batch_aps:
                                print(f'  - Device Name: {ap_data.get("name", "Unknown")}')
                                logging.debug(f'  - Device Name: {ap_data.get("name", "Unknown")}')
                                print(f'    MAC Address: {ap_data.get("macAddress", "Unknown")}')
                                logging.debug(f'    MAC Address: {ap_data.get("macAddress", "Unknown")}')
                            
                            print(f'\n  → Adding planned AP positions...')
                            logging.debug(f'  -> Adding planned AP positions...')

                            # Call the add_planned_access_points_positions API
                            add_task_id = dnac.add_planned_access_points_positions(
                                floor_id=floor_id,
                                positions_data=batch_aps
                            )

                            if add_task_id:
                                if add_task_id:
                                    print(f'  ✓ Add Planned AP positions task created: {add_task_id}')
                                    logging.debug(f'  [OK] Add Planned AP positions task created: {add_task_id}')
                                    print(f'  → Monitoring task status...')
                                    logging.debug(f'  -> Monitoring task status...')
                                    
                                    # Poll task status until completion
                                    max_wait = 120  # 2 minutes max wait
                                    poll_interval = 5  # Check every 5 seconds
                                    start_time = time.time()
                                    
                                    while time.time() - start_time < max_wait:
                                        task_info = dnac.get_tasks_by_id(add_task_id)
                                        
                                        if task_info:
                                            task_status = task_info.get('status', '').upper()
                                            
                                            if task_status == 'SUCCESS':
                                                print(f'  ✓ AP positions updated successfully')
                                                logging.debug(f'  [OK] AP positions updated successfully')
                                                # Update status for devices in this batch
                                                for ap_data in batch_aps:
                                                    device_name = ap_data.get('name')
                                                    if device_name in device_map:
                                                        device_map[device_name]['Planned AP Add Status'] = 'Success'
                                                        device_map[device_name]['Planned AP Add Task ID'] = add_task_id
                                                break
                                            elif task_status == 'FAILURE':
                                                error_msg = task_info.get('failureReason', 'Unknown error')
                                                print(f'  ✗ Update failed: {error_msg}')
                                                logging.debug(f'  [FAIL] Update failed: {error_msg}')
                                                for ap_data in batch_aps:
                                                    ap_name = ap_data.get('name')
                                                    if ap_name in device_map:
                                                        device_map[ap_name]['Planned AP Add Status'] = f'Failed: {error_msg}'
                                                        device_map[ap_name]['Planned AP Add Task ID'] = add_task_id
                                                break
                                            else:
                                                print(f'  → Task status: {task_status}')
                                                logging.debug(f'  -> Task status: {task_status}')
                                                time.sleep(poll_interval)
                                        else:
                                            print(f'  ! Warning: Could not retrieve task status')
                                            logging.debug(f'  ! Warning: Could not retrieve task status')
                                            time.sleep(poll_interval)
                                    
                                    # Check if we timed out
                                    if time.time() - start_time >= max_wait:
                                        print(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                                        logging.debug(f'  ! Timeout: Task did not complete within {max_wait} seconds')
                                        for ap_data in batch_aps:
                                            ap_name = ap_data.get('name')
                                            if ap_name in device_map:
                                                device_map[ap_name]['Planned AP Add Status'] = 'Timeout'
                                                device_map[ap_name]['Planned AP Add Task ID'] = add_task_id
                            else:
                                print(f'  ✗ Failed to add planned AP positions (no taskId returned)')
                                logging.debug(f'  [FAIL] Failed to add planned AP positions (no taskId returned)')
                                for ap_data in batch_aps:
                                    ap_name = ap_data.get('name')
                                    if ap_name in device_map:
                                        device_map[ap_name]['Planned AP Add Status'] = 'Failed to create request'
                                        device_map[ap_name]['Planned AP Add Task ID'] = 'N/A'
                    else:
                        print(f'\n{"="*80}')
                        
                        print(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
                        logging.debug(f'FLOOR {floor_num}/{len(floors_to_update)}: {floor_name}')
                        print(f'  ! No APs with valid position data to update')
                        logging.debug(f'  ! No APs with valid position data to update')
                        print(f'{"="*80}')
                        
                print(f'\n{"="*80}')
                
                print(f'AP POSITION UPDATE COMPLETE')
                logging.debug(f'AP POSITION UPDATE COMPLETE')
                print(f'{"="*80}')
                
            else:
                print('\nNo devices with valid position data to update')
                logging.debug('No devices with valid position data to update')
            
            print('='*80)
            
            # Save updated CSV with UUIDs
            logging.debug(f'devices_with_uuids: {json.dumps(results, indent=2)}')
            logging.info(f'\nSaving results to CSV file with UUIDs...')
            save_devices_with_uuids(results, fieldnames)
            logging.info(f'\nFinished saving results to CSV file with UUIDs...')
            
            # Print comprehensive summary
            print('\n' + '='*80)
             
            print('PROCESSING SUMMARY')
            logging.debug('PROCESSING SUMMARY')
            print('='*80)
            
            # Device Lookup Statistics
            total_devices = len(results)
            uuid_success = sum(1 for r in results if r.get('Get Device Status') == 'Success' or 'Success' in r.get('Get Device Status', ''))
            uuid_not_found = sum(1 for r in results if r.get('Get Device Status') == 'Not Found')
            uuid_failed = sum(1 for r in results if r.get('Get Device Status') == 'Failed')
            
            print(f'\n1. DEVICE LOOKUP:')
            logging.debug(f'1. DEVICE LOOKUP:')
            print(f'   Total devices processed: {total_devices}')
            logging.debug(f'   Total devices processed: {total_devices}')
            print(f'   ✓ UUIDs retrieved: {uuid_success}')
            logging.debug(f'   [OK] UUIDs retrieved: {uuid_success}')
            print(f'   ✗ Not found: {uuid_not_found}')
            logging.debug(f'   [FAIL] Not found: {uuid_not_found}')
            print(f'   ✗ Failed: {uuid_failed}')
            logging.debug(f'   [FAIL] Failed: {uuid_failed}')
            
            # Site ID Lookup Statistics
            site_success = sum(1 for r in results if 'Success' in r.get('Get Site Status', ''))
            site_not_found = sum(1 for r in results if r.get('Get Site Status') == 'Not Found')
            site_failed = sum(1 for r in results if r.get('Get Site Status') == 'Failed')
            
            print(f'\n2. SITE ID LOOKUP:')
            logging.debug(f'2. SITE ID LOOKUP:')
            print(f'   ✓ Site IDs retrieved: {site_success}')
            logging.debug(f'   [OK] Site IDs retrieved: {site_success}')
            print(f'   ✗ Not found: {site_not_found}')
            logging.debug(f'   [FAIL] Not found: {site_not_found}')
            print(f'   ✗ Failed: {site_failed}')
            logging.debug(f'   [FAIL] Failed: {site_failed}')
            
            # Unassignment Statistics
            unassign_attempted = sum(1 for r in results if r.get('Unassign Status'))
            unassign_success = sum(1 for r in results if r.get('Unassign Status') == 'Success')
            unassign_timeout = sum(1 for r in results if r.get('Unassign Status') == 'Timeout')
            unassign_failed = sum(1 for r in results if r.get('Unassign Status', '').startswith('Failed'))
            
            print(f'\n3. DEVICE UNASSIGNMENT:')
            logging.debug(f'3. DEVICE UNASSIGNMENT:')
            print(f'   Devices with current assignment: {unassign_attempted}')
            logging.debug(f'   Devices with current assignment: {unassign_attempted}')
            print(f'   ✓ Successfully unassigned: {unassign_success}')
            logging.debug(f'   [OK] Successfully unassigned: {unassign_success}')
            print(f'   ⏱ Timeout: {unassign_timeout}')
            logging.debug(f'   [TIMEOUT] Timeout: {unassign_timeout}')
            print(f'   ✗ Failed: {unassign_failed}')
            logging.debug(f'   [FAIL] Failed: {unassign_failed}')
            
            # Assignment Statistics
            assign_attempted = sum(1 for r in results if r.get('Assign Status'))
            assign_success = sum(1 for r in results if r.get('Assign Status') == 'Success')
            assign_timeout = sum(1 for r in results if r.get('Assign Status') == 'Timeout')
            assign_failed = sum(1 for r in results if r.get('Assign Status', '').startswith('Failed'))
            
            print(f'\n4. DEVICE ASSIGNMENT:')
            logging.debug(f'4. DEVICE ASSIGNMENT:')
            print(f'   Devices ready for assignment: {assign_attempted}')
            logging.debug(f'   Devices ready for assignment: {assign_attempted}')
            print(f'   ✓ Successfully assigned: {assign_success}')
            logging.debug(f'   [OK] Successfully assigned: {assign_success}')
            print(f'   ⏱ Timeout: {assign_timeout}')
            logging.debug(f'   [TIMEOUT] Timeout: {assign_timeout}')
            print(f'   ✗ Failed: {assign_failed}')
            logging.debug(f'   [FAIL] Failed: {assign_failed}')
            
            # AP Position Retrieval Statistics
            ap_position_retrieved = sum(1 for r in results if r.get('AP Position Status') == 'Retrieved')
            ap_position_not_found = sum(1 for r in results if r.get('AP Position Status') == 'Not Found')
            ap_position_no_data = sum(1 for r in results if r.get('AP Position Status') == 'No Data')
            ap_position_error = sum(1 for r in results if r.get('AP Position Status') == 'API Error')
            
            print(f'\n5. AP POSITION RETRIEVAL:')
            logging.debug(f'5. AP POSITION RETRIEVAL:')
            print(f'   ✓ Positions retrieved: {ap_position_retrieved}')
            logging.debug(f'   [OK] Positions retrieved: {ap_position_retrieved}')
            print(f'   ✗ Not found on floor: {ap_position_not_found}')
            logging.debug(f'   [FAIL] Not found on floor: {ap_position_not_found}')
            print(f'   ! No data available: {ap_position_no_data}')
            logging.debug(f'   ! No data available: {ap_position_no_data}')
            print(f'   ✗ API error: {ap_position_error}')
            logging.debug(f'   [FAIL] API error: {ap_position_error}')
            
            # Planned AP Addition Statistics
            planned_ap_attempted = sum(1 for r in results if r.get('Planned AP Add Status'))
            planned_ap_success = sum(1 for r in results if 'Success' in r.get('Planned AP Add Status', ''))
            planned_ap_timeout = sum(1 for r in results if r.get('Planned AP Add Status') == 'Timeout')
            planned_ap_failed = sum(1 for r in results if r.get('Planned AP Add Status', '').startswith('Failed'))
            
            print(f'\n6. PLANNED AP ADDITION:')
            logging.debug(f'6. PLANNED AP ADDITION:')
            print(f'   APs to add as planned APs: {planned_ap_attempted}')
            logging.debug(f'   APs to add as planned APs: {planned_ap_attempted}')
            print(f'   ✓ Successfully added: {planned_ap_success}')
            logging.debug(f'   [OK] Successfully added: {planned_ap_success}')
            print(f'   ⏱ Timeout: {planned_ap_timeout}')
            logging.debug(f'   [TIMEOUT] Timeout: {planned_ap_timeout}')
            print(f'   ✗ Failed: {planned_ap_failed}')
            logging.debug(f'   [FAIL] Failed: {planned_ap_failed}')
            
            # Overall Status
            fully_successful = sum(1 for r in results if 
                                  r.get('Get Device Status') == 'Success' and
                                  'Success' in r.get('Get Site Status', '') and
                                  r.get('Assign Status') == 'Success' and
                                  'Success' in r.get('Planned AP Add Status', ''))
            
            print(f'\n7. OVERALL:')
            logging.debug(f'7. OVERALL:')
            print(f'   ✓ Fully completed (all steps): {fully_successful}/{total_devices}')
            logging.debug(f'   [OK] Fully completed (all steps): {fully_successful}/{total_devices}')
            print(f'   Success rate: {(fully_successful/total_devices*100):.1f}%' if total_devices > 0 else '   Success rate: N/A')
            logging.debug(f'   Success rate: {(fully_successful/total_devices*100):.1f}%' if total_devices > 0 else '   Success rate: N/A')
            
            print('='*80)

        return results
            
    except Exception as e:
        print(f'Error processing CSV file: {e}')
        logging.debug(f'Error processing CSV file: {e}')
        import traceback
        traceback.print_exc()
        
def save_devices_with_uuids(results, original_fieldnames):
    if not results:
        return
    
    #timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    #filename = f'devices_with_uuids_{timestamp}.csv'
    filename = f'devices_with_result.csv'
    
    try:
        # Add new columns at the beginning
        new_fieldnames = ['Device UUID', 'Device IP', 'Current Device Location', 'Get Device Status', 
                         'MAC Address', 'Current AP Position and Radios', 'New Floor ID', 'Get Site Status', 'Unassign Status', 'Unassign Task ID',
                         'Assign Status', 'Assign Task ID', 'AP Position', 'AP Radios', 
                         'AP Position Status', 'Planned AP Add Status', 'Planned AP Add Task ID'] + list(original_fieldnames)
        
        with open(filename, 'w', newline='', encoding='utf-8') as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=new_fieldnames, extrasaction='ignore')
            writer.writeheader()
            
            for result in results:
                writer.writerow(result)
        
        print(f'\nUpdated CSV saved to: {filename}')
        logging.debug(f'Updated CSV saved to: {filename}')
        print(f'New columns added: "Device UUID", "Device IP", "Current Device Location", "Get Device Status", "MAC Address", "Current AP Position and Radios", "New Floor ID", "Get Site Status", "Unassign Status", "Unassign Task ID", "Assign Status", "Assign Task ID", "AP Position", "AP Radios", "AP Position Status", "Planned AP Add Status", "Planned AP Add Task ID"')
        logging.debug(f'New columns added: "Device UUID", "Device IP", "Current Device Location", "Get Device Status", "MAC Address", "Current AP Position and Radios", "New Floor ID", "Get Site Status", "Unassign Status", "Unassign Task ID", "Assign Status", "Assign Task ID", "AP Position", "AP Radios", "AP Position Status", "Planned AP Add Status", "Planned AP Add Task ID"')
        
    except Exception as e:
        print(f'Error saving results: {e}')
        logging.debug(f'Error saving results: {e}')
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    main()
