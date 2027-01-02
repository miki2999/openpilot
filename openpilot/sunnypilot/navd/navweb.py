#!/usr/bin/env python3
"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

A page on the device's Wi-Fi for setting the navigation destination and Mapbox token from a phone.
"""
import fcntl
import http.client
import io
import ipaddress
import json
import math
import re
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import NamedTuple
from urllib.parse import SplitResult, parse_qs, unquote_plus, urljoin, urlsplit

import requests

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navigation.helpers import PHONE_MAX_DELAY, fix_delay, latest_gps_source
from openpilot.sunnypilot.navd.helpers import Coordinate
from openpilot.sunnypilot.navd.israel import LATITUDES, LONGITUDES, in_israel
from openpilot.sunnypilot.navd.navdrives import ERRORS_HE as DRIVES_ERRORS_HE, NO_DRIVE, ONE_AT_A_TIME, PATH as DRIVE_PATH, NavDrives, tar_size
from openpilot.sunnypilot.navd.navmap import NavMap
from openpilot.sunnypilot.navd.navmappage import MAP_PAGE
from openpilot.sunnypilot.navd.navpage import page
from openpilot.sunnypilot.navd.navreports import ERRORS_HE as REPORTS_ERRORS_HE
from openpilot.sunnypilot.navd.navreports import NavReports
from openpilot.sunnypilot.navd.navsummary import PATH as SUMMARY_PATH, NavSummary
from openpilot.sunnypilot.navd.navupdate import ERRORS_HE as UPDATE_ERRORS_HE, NOT_PAIRED, NOT_PARKED, NavUpdate

PORT = 8082
WIFI_INTERFACE = 'wlan0'  # the comma's Wi-Fi, also its hotspot's; its cellular link is another interface
SIOCGIFADDR = 0x8915  # Linux ioctl: an interface's IPv4 address
LOOPBACK = '127.0.0.1'
MAX_BODY = 4096
MAX_HEADERS = 16384  # bytes of request headers: a browser sends about 1 KB, and the stdlib alone allows 100 lines of 64 KB
MAX_CONNECTIONS = 12  # open at once: a phone's browser opens a few
MAX_CONNECTION_TIME = 15.  # s from accept to close, even while the client keeps sending
GEOCODE_URL = "https://api.mapbox.com/search/geocode/v6/forward"
SHORT_LINK_HOSTS = ('maps.app.goo.gl', 'maps.apple')  # shared map links that redirect to one with the place in it
MAX_REDIRECTS = 5
# OpenStreetMap's places and businesses, found as they're typed, without a token. Only used for Israel, where Mapbox knows little.
PHOTON_URL = "https://photon.komoot.io/api/"
PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
PHOTON_HEADERS = {'User-Agent': 'openpilot navigation'}
STOPS = ('bus_stop', 'platform', 'stop_position')  # OSM values
MAX_PLACES = 8
MAX_RECENT = 8
SLOTS = ('home', 'work')
SAME_PLACE = 150.  # m between two results with the same name, at most, to be one

LINK = re.compile(r'https?://\S+')
COORDINATES = re.compile(r'^\s*(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*$')
GOOGLE_PLACE = re.compile(r'!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)')  # the place itself, not the map's viewport
GOOGLE_STOP = re.compile(r'!1d(-?\d{1,3}\.\d+)!2d(-?\d{1,2}\.\d+)')  # a directions stop, longitude first
WAZE_GEOHASH = re.compile(r'/ul/h([0-9b-hjkmnp-z]{6,12})/?$')
WAZE_STOP = re.compile(r'^ll\.(-?\d{1,2}\.\d+),\s*(-?\d{1,3}\.\d+)$')
GEOHASH = '0123456789bcdefghjkmnpqrstuvwxyz'
GOOGLE_VIEWPORT = re.compile(r'@(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)')
COORDINATE_KEYS = ('destination', 'daddr', 'q', 'query', 'coordinate', 'll')  # best first: Google's ll is the map's center
TEXT_KEYS = ('destination', 'daddr', 'q', 'query', 'address')

OFFLINE = "The device is offline: connect it to the internet and try again"
LINK_FAILED = "Couldn't open that link: copy it from your maps app again, or paste the place's coordinates"
MAPBOX_ERRORS = {
  401: "The Mapbox token is missing or invalid: save a valid one below",
  403: "The Mapbox token is missing or invalid: save a valid one below",
  422: "Mapbox couldn't read that address: shorten it and try again",
  429: "Too many searches: try again shortly",
}
MAPBOX_FAILED = "Mapbox isn't answering right now: try again shortly"
NO_TOKEN = 'Add a Mapbox token to search, or paste a map link or coordinates instead'
NO_TOKEN_LINK = 'A Mapbox token is needed to look up this link: save one below, or paste the coordinates instead'
NO_COORDINATES = 'No coordinates found: paste "latitude, longitude" or a Google or Apple Maps link'
ERRORS_HE = {
  OFFLINE: 'המכשיר לא מחובר לאינטרנט. חבר אותו ונסה שוב.',
  LINK_FAILED: 'הקישור לא נפתח. העתק אותו שוב מהאפליקציה, או חפש את המקום בשם.',
  MAPBOX_ERRORS[401]: 'ה-Mapbox token חסר או לא תקין. שמור token תקין בהגדרות למטה.',
  MAPBOX_ERRORS[422]: 'החיפוש ארוך מדי. נסה לקצר.',
  MAPBOX_ERRORS[429]: 'יותר מדי חיפושים. נסה שוב בעוד רגע.',
  MAPBOX_FAILED: 'החיפוש לא זמין כרגע. נסה שוב בעוד רגע.',
  NO_TOKEN: 'כדי לחפש כאן צריך לשמור Mapbox token בהגדרות למטה.',
  NO_TOKEN_LINK: 'כדי לפתוח את הקישור הזה צריך לשמור Mapbox token בהגדרות למטה.',
  NO_COORDINATES: 'לא מצאתי מיקום בקישור. נסה לחפש את המקום בשם.',
}

GPS_SERVICES = ('gpsLocation', 'gpsLocationExternal')
SERVICES = [*GPS_SERVICES, 'navInstruction', 'navRoute', 'managerState', 'ubloxGnss', 'roadReportsSP']
# Comma devices with a u-blox chip on /dev/ttyHS0 run pigeond, which talks to the chip, and ubloxd, which decodes what it
# sends; the others run qcomgpsd, for the GPS in the Quectel modem. The manager runs them only while the car is on.
RECEIVERS = {'u-blox': (('pigeond', 'ubloxd'), 'gpsLocationExternal'), 'Quectel modem': (('qcomgpsd',), 'gpsLocation')}
GPS_PROCESSES = tuple(name for names, _ in RECEIVERS.values() for name in names)
ANTENNA = {'ok': 'antenna OK', 'short': 'antenna short-circuited', 'open': 'antenna not connected',  # what the u-blox's antenna check says
           'init': 'antenna check starting', 'dontknow': "antenna check not available on this chip"}
ANTENNA_POWER = {'on': 'antenna powered', 'off': 'antenna not powered', 'dontknow': 'antenna power unknown'}
AGC_FULL_SCALE = 8191  # the u-blox's gain control count at full scale: the weaker the signal from the antenna, the higher
# Phone GPS: phonegpsd, which the manager runs while the car is on, with PhoneGps on beside a u-blox, publishes the phone's
# fixes as gpsLocation (source iOS), and writes how it's linked to the phone and what comes in to PhoneGpsStatus
PHONE_PROCESS = 'phonegpsd'
PHONE_LINKS = {
  'connected': 'connected to the phone at {host}',
  'connecting': 'connecting to the phone at {host}, port {port}',
  'refused': 'not connected: the phone at {host} refuses port {port}: is the app sharing in socket mode on that port?',
  'unreachable': "not connected: can't reach the phone at {host}: is the comma on the iPhone's hotspot?",
  'timeout': "not connected: the phone at {host} doesn't answer on port {port}: is the app running?",
  'closed': 'not connected: the phone closed the connection',
  'silent': 'not connected: the connection went quiet',
  'failed': 'not connected',
  'no_wifi': "not connected: the comma isn't on Wi-Fi: join the iPhone's hotspot",
  'no_gateway': "not connected: the comma's Wi-Fi has no gateway: join the iPhone's hotspot",
}
PHONE_DATA = {
  'starting': 'checking its first fixes',
  'inaccurate': 'its fixes are too inaccurate to use',
  'delayed': f"its fixes arrive over {PHONE_MAX_DELAY:.0f} s after they were taken: not used (is the iPhone's time set automatically?)",
  'late': 'its fixes arrive late, held up on the way: not used',
  'jump': 'its fixes jump farther than the car could drive: not used',
  'incomplete': 'its fixes have no speed or course: not used',
  'no_fix': 'the phone has no GPS fix',
  'no_rmc': "no RMC sentences, which have the speed and date: turn on RMC in the app's NMEA settings",
  'unreadable': "its data can't be read as NMEA (with GPS2IP, set the iPhone to 24-hour time)",
}


class Place(NamedTuple):
  coordinates: tuple[float, float] | None
  name: str = ''  # what the link calls the place, to show
  query: str = ''  # what to look up when the link has no coordinates


class LinkError(Exception):
  """A share link that didn't lead to a map link."""


def valid_coordinates(latitude: float, longitude: float) -> bool:
  return -90 <= latitude <= 90 and -180 <= longitude <= 180 and (latitude, longitude) != (0, 0)


def coordinates_in(text: str) -> tuple[float, float] | None:
  """(latitude, longitude) from 'lat, lon', else None."""
  match = COORDINATES.match(text)
  if match and valid_coordinates(float(match[1]), float(match[2])):
    return float(match[1]), float(match[2])
  return None


def short_link(url: str) -> bool:
  """Whether url is a share link to expand: https on exactly a short-link host, with nothing that URL parsers read differently."""
  # requests ends the host at a backslash and urlsplit doesn't, so https://evil.example\@maps.app.goo.gl/x would pass a
  # hostname check here and then connect to evil.example. Userinfo, a port or whitespace can hide a host too.
  if not (url.isascii() and url.isprintable()) or any(c in ' \\@' for c in url):
    return False
  scheme, _, rest = url.partition('://')
  return scheme == 'https' and re.split('[/?#]', rest, maxsplit=1)[0] in SHORT_LINK_HOSTS


def resolve_link(url: str) -> str:
  """The map link behind a share link, which only carries an ID, else url itself. Only short-link hosts are ever fetched."""
  for _ in range(MAX_REDIRECTS):
    if not short_link(url):
      return url
    # one redirect at a time, so that each URL is checked before it's fetched
    with requests.get(url, allow_redirects=False, timeout=5, stream=True) as response:
      location = response.headers.get('Location') if response.is_redirect else None
    if not location:
      raise LinkError("the share link didn't redirect")
    url = urljoin(url, location)
  if short_link(url):
    raise LinkError("too many redirects")
  return url


def waze_coordinates(url: SplitResult) -> tuple[float, float] | None:
  """The place a Waze share link points to, else None: in its path as a geohash (/ul/h...), or in to=ll.<lat>,<lon>. Its
  plain ll= is read like the other links'."""
  if (url.hostname or '').removeprefix('www.') not in ('waze.com', 'ul.waze.com'):
    return None
  if (stop := WAZE_STOP.match(parse_qs(url.query).get('to', [''])[0])) is not None:
    return float(stop[1]), float(stop[2])
  if (match := WAZE_GEOHASH.search(url.path)) is None:
    return None
  ranges = [[-180., 180.], [-90., 90.]]  # longitude first
  bits = ''.join(f'{GEOHASH.index(character):05b}' for character in match[1])
  for i, bit in enumerate(bits):
    span = ranges[i % 2]
    span[0 if bit == '1' else 1] = sum(span) / 2
  return sum(ranges[1]) / 2, sum(ranges[0]) / 2


def interstitial(url: SplitResult) -> bool:
  """Whether url is Google's cookie consent or unusual traffic page, which has the page it's in front of as continue=."""
  host = url.hostname or ''
  return host.startswith('consent.google.') or (url.path.startswith('/sorry') and re.match(r'(www\.)?google\.', host) is not None)


def read_link(link: str) -> Place:
  """The place a Google or Apple Maps link points to: its coordinates when the link has them, and its name or address."""
  url = urlsplit(link)
  if interstitial(url):  # the link it continues to, never the page itself
    url = urlsplit(parse_qs(url.query).get('continue', [''])[0])
    if interstitial(url):
      return Place(None)
  if (waze := waze_coordinates(url)) is not None and valid_coordinates(*waze):
    return Place(waze)
  query = {key: values[0].strip() for key, values in parse_qs(url.query).items()}
  segments = [unquote_plus(segment).strip() for segment in url.path.split('/')]
  path = '/'.join(segments)

  # Google: /maps/place/<name>, /maps/search/<text>, /maps/dir/<stop>/.../<stop> or /maps/@<viewport>, then the viewport and data
  after = segments[segments.index('maps') + 1:] if 'maps' in segments else []
  kind = after[0] if after else ''
  stops = [s for s in after[1:] if s and not s.startswith('@') and '=' not in s]
  if kind == 'dir':
    stop = stops[-1] if stops else ''  # the destination: the first stop is where the directions start
  else:
    stop = stops[0] if stops and kind in ('place', 'search') else ''

  pairs = COORDINATES.findall(stop)
  if kind == 'dir':
    # stops have their pairs in order, but only when they have one: with fewer pairs than stops the last pair may be an
    # earlier stop's, even the start, so it's only the destination's when every stop has one
    stop_pairs = GOOGLE_STOP.findall(path)
    if len(stop_pairs) >= len(stops):
      pairs += [(latitude, longitude) for longitude, latitude in stop_pairs[-1:]]
  pairs += GOOGLE_PLACE.findall(path)[-1:]
  for key in COORDINATE_KEYS:
    pairs += COORDINATES.findall(query.get(key, ''))
  if kind == 'place' or kind.startswith('@'):  # the map's center: the place on a place link, and all a link to the map has
    pairs += GOOGLE_VIEWPORT.findall(path)[:1]
  candidates = [(float(latitude), float(longitude)) for latitude, longitude in pairs]
  coordinates = next((c for c in candidates if valid_coordinates(*c)), None)

  texts = [text for text in (stop, *(query.get(key, '') for key in TEXT_KEYS)) if text and not COORDINATES.match(text)]
  text = texts[0] if texts else ''
  return Place(coordinates, ' '.join((query.get('name') or text).split())[:200], text)


def place_from_text(text: str) -> Place:
  """The place in pasted text: from the first map link in it, expanding a share link (which fetches it), else from 'lat, lon'."""
  link = LINK.search(text)
  return read_link(resolve_link(link[0])) if link else Place(coordinates_in(text))


def search_text(text: str) -> str:
  """text as Mapbox takes it: one line without semicolons, of at most 20 words and numbers and 256 characters."""
  text = ' '.join(text.replace(';', ' ').split())
  words = list(re.finditer(r'\w+', text))
  if len(words) > 20:
    text = text[:words[19].end()]
  return text[:256].rstrip()


def geocode(query: str, token: str, near: tuple[float, float] | None) -> list[dict]:
  """Places matching an address search, nearest first when the position is known."""
  query = search_text(query)
  if not query:
    return []
  options = {'q': query, 'access_token': token, 'limit': 5, 'autocomplete': 'false'}
  if near is not None:
    options['proximity'] = f'{near[1]},{near[0]}'
  response = requests.get(GEOCODE_URL, params=options, timeout=10)
  response.raise_for_status()
  places = []
  for feature in response.json().get('features', []):
    properties = feature.get('properties') or {}
    coordinates = properties.get('coordinates') or {}
    # a routable point is the spot on the road for the place, not the middle of its building
    point = next(iter(coordinates.get('routable_points') or []), coordinates)
    if 'latitude' not in point:
      longitude, latitude = feature['geometry']['coordinates']
      point = {'latitude': latitude, 'longitude': longitude}
    places.append({'place_name': properties.get('full_address') or properties.get('name') or query,
                   'latitude': float(point['latitude']), 'longitude': float(point['longitude'])})
  return places


def distance_between(a: tuple[float, float], b: tuple[float, float]) -> float:
  return Coordinate(*a).distance_to(Coordinate(*b))


def photon_place(feature: dict) -> dict | None:
  """One of Photon's results as a place to show, else None."""
  properties = feature.get('properties') or {}
  longitude, latitude = feature['geometry']['coordinates']
  street = ' '.join(filter(None, (properties.get('street'), properties.get('housenumber'))))
  city = properties.get('city') or properties.get('county') or ''
  name = properties.get('name') or street
  if not name or not valid_coordinates(latitude, longitude):
    return None
  detail = ', '.join(part for part in (street, city) if part and part != name)
  return {'place_name': ', '.join(filter(None, (name, detail))), 'name': name, 'detail': detail,
          'latitude': float(latitude), 'longitude': float(longitude)}


def search_israel(query: str, near: tuple[float, float] | None) -> list[dict]:
  """Places in Israel matching a name, an address, or the start of one."""
  query = search_text(query)
  if not query:
    return []
  options = {'q': query, 'limit': 15, 'bbox': f'{LONGITUDES[0]},{LATITUDES[0]},{LONGITUDES[1]},{LATITUDES[1]}'}
  if near is not None:  # only roughly where the car is: about 10 km
    options |= {'lat': round(near[0], 1), 'lon': round(near[1], 1)}
  response = requests.get(PHOTON_URL, params=options, headers=PHOTON_HEADERS, timeout=5)
  response.raise_for_status()
  features = response.json().get('features', [])
  # many stops are named after the place beside them: only shown when there's nothing else
  features = [f for f in features if (f.get('properties') or {}).get('osm_value') not in STOPS] or features
  return [place for feature in features if (place := photon_place(feature)) is not None]


def address_near(latitude: float, longitude: float) -> str:
  """The address nearest to a position in Israel, to show, else ''."""
  try:
    response = requests.get(PHOTON_REVERSE_URL, params={'lat': latitude, 'lon': longitude}, headers=PHOTON_HEADERS, timeout=3)
    response.raise_for_status()
    feature = response.json()['features'][0]
    properties = feature['properties']
    if properties.get('type') not in ('house', 'street', None):  # only the city: no help to tell where it is
      return ''
    if properties.get('street'):  # its address, not the shop that happens to be the nearest
      feature = {**feature, 'properties': {**properties, 'name': None}}
    place = photon_place(feature)
  except (requests.RequestException, ValueError, LookupError, TypeError, AttributeError) as e:
    cloudlog.error(f"navweb: address lookup failed: {type(e).__name__}")
    return ''
  return place['place_name'] if place is not None else ''


def without_repeats(places: list[dict]) -> list[dict]:
  """places without those that repeat an earlier one: a street in parts, or a place that both searches found."""
  kept: list[dict] = []
  for place in places:
    position = place['latitude'], place['longitude']
    if not any(place['place_name'] == other['place_name'] or
               (place.get('name') and place['name'] == other.get('name') and
                distance_between(position, (other['latitude'], other['longitude'])) < SAME_PLACE) for other in kept):
      kept.append(place)
  return kept


def mapbox_error(e: requests.RequestException) -> str:
  """What to tell the user about a failed Mapbox request: never the error itself, whose URL has the access token."""
  if isinstance(e, requests.ConnectionError):
    return OFFLINE
  if e.response is not None and e.response.status_code in MAPBOX_ERRORS:
    return MAPBOX_ERRORS[e.response.status_code]
  return MAPBOX_FAILED


def last_gps_position(params: Params) -> tuple[float, float] | None:
  """(latitude, longitude) of the last GPS fix saved, else None."""
  data = params.get("LastGPSPosition")
  if not data:
    return None
  try:
    if data.startswith(b'{'):
      # the JSON that osm_map_data writes for mapd to the memory params, which on macOS are these
      position = json.loads(data)
      latitude, longitude = float(position['latitude']), float(position['longitude'])
    else:
      # the gpsLocationExternal event ubloxd saves about once a minute with a fix
      with log.Event.from_bytes(data) as event:
        latitude, longitude = event.gpsLocationExternal.latitude, event.gpsLocationExternal.longitude
  except Exception:  # unreadable: searches just aren't biased
    return None
  return (latitude, longitude) if valid_coordinates(latitude, longitude) else None


def wifi_address() -> str | None:
  """The Wi-Fi interface's IPv4 address now, else None."""
  try:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
      ifreq = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack('256s', WIFI_INTERFACE.encode()))
  except OSError:  # no address: not connected
    return None
  return socket.inet_ntoa(ifreq[20:24])


def serves(local_address: str) -> bool:
  """Whether to answer a connection that came in at this address of the device: from the device itself or over its Wi-Fi,
  never over its cellular link, where anyone on the carrier's network may reach it. The page has no password, but for updates. A machine
  without Wi-Fi, such as a PC, answers on every address."""
  if local_address == LOOPBACK:
    return True
  try:
    socket.if_nametoindex(WIFI_INTERFACE)
  except OSError:
    return True
  return local_address == wifi_address()


def device_host(host: str) -> bool:
  """Whether a Host header names the device by an IP address or as localhost, which a rebound DNS name never does."""
  name, _, port = host.rpartition(':')
  if not (port.isascii() and port.isdigit()):  # no port to strip
    name = host
  if name.startswith('[') and name.endswith(']'):  # an IPv6 address
    name = name[1:-1]
  if name.lower() == 'localhost':
    return True
  try:
    ipaddress.ip_address(name)
  except ValueError:
    return False
  return True


def field(struct, name: str):
  """struct.name, else None: for a field this build's schema lacks, a union member that isn't set, or no struct at all."""
  try:
    return getattr(struct, name)
  except Exception:  # AttributeError, or capnp's KjException for a union member that isn't set
    return None


def entry(table, key: str):
  """table[key], else None: for a table, or a SubMaster, without it."""
  try:
    return table[key]
  except Exception:  # KeyError, or TypeError for no table at all
    return None


def known(value, kind: type) -> bool | int | float | None:
  """value as kind (bool, int or float) when it's one, else None, which the page shows as unknown. Never NaN or infinity,
  which aren't JSON: the page couldn't read its state."""
  if kind is bool or isinstance(value, bool):
    return value if kind is bool and isinstance(value, bool) else None
  if not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
    return None
  try:
    return kind(value)
  except OverflowError:  # an integer too big for a float
    return None


def name_of(read) -> str | None:
  """The name read() gives, such as a capnp enum's value or the member of a union that's set, else None."""
  try:
    value = read()
    return None if value is None else str(value)
  except Exception:  # a field this build's schema lacks, a union member that isn't set, or a value it doesn't name
    return None


def received(sm, service: str) -> float | None:
  """When sm last received a message of service (monotonic seconds), else None: also before it ever has."""
  return known(entry(field(sm, 'recv_time'), service), float) if entry(field(sm, 'seen'), service) is True else None


def location(sm, service: str, used: bool) -> dict:
  """The last message of a location service as the page shows it, used: whether latest_gps_source took the position from it."""
  seen = known(entry(field(sm, 'seen'), service), bool)
  message = entry(sm, service) if seen else None  # before the first message, a SubMaster has a placeholder
  return {'seen': seen, 'valid': known(entry(field(sm, 'valid'), service), bool) if seen else None,
          'hasFix': known(field(message, 'hasFix'), bool), 'satelliteCount': known(field(message, 'satelliteCount'), int),
          'horizontalAccuracy': known(field(message, 'horizontalAccuracy'), float),
          'verticalAccuracy': known(field(message, 'verticalAccuracy'), float), 'speed': known(field(message, 'speed'), float), 'used': used}


def gps_processes(manager_state, names: tuple[str, ...] = GPS_PROCESSES) -> dict[str, dict | None]:
  """Each of these processes as the manager last reported it, None for one it didn't list."""
  processes: dict[str, dict | None] = dict.fromkeys(names)
  try:
    listed = list(field(manager_state, 'processes') or [])
  except TypeError:  # not a list
    listed = []
  for process in listed:
    name = field(process, 'name')
    if isinstance(name, str) and name in processes:
      processes[name] = {'running': known(field(process, 'running'), bool), 'shouldBeRunning': known(field(process, 'shouldBeRunning'), bool),
                         'exitCode': known(field(process, 'exitCode'), int)}
  return processes


def age(now: float, then: float | None) -> float | None:
  return None if then is None else round(now - then, 2)


class GpsDetails:
  """What the page shows of the GPS, to tell apart why there's no fix: the receiver's processes not running, running without
  sending anything, messages without a fix, or a fix that latest_gps_source rejects. It only reads, and never raises: what
  it can't read is unknown, None."""

  def __init__(self):
    self.locations = {service: (None, location(None, service, False)) for service in GPS_SERVICES}  # (when received, the message)
    self.processes: dict[str, dict | None] | None = None  # from the manager's last managerState
    self.processes_time: float | None = None
    self.ublox_time: float | None = None  # ubloxd sends only what it decodes from the chip's data
    self.satellites: int | None = None  # in the last measurement report: those the chip receives
    self.satellites_time: float | None = None
    self.antenna: str | None = None
    self.hardware: dict | None = None  # the chip's last hardware report: antenna check and power, noise, gain and interference
    self.hardware_time: float | None = None
    self.source: str | None = None  # where latest_gps_source took the position from: the phone or the comma, else None
    self.phone_process: dict | None = None  # phonegpsd as the manager last reported it
    self.phone_fix: tuple[float | None, dict] | None = None  # (when received, the message and its delay) of the phone's last fix

  def update(self, sm, source: str | None) -> None:
    """After each update of sm, with the service latest_gps_source took the position from."""
    for service in GPS_SERVICES:
      self.locations[service] = received(sm, service), location(sm, service, source == service)
    phone = name_of(lambda: entry(sm, 'gpsLocation').source) == 'iOS'  # phonegpsd's, where qcomgpsd's would be on another device
    self.source = None if source is None else 'phone' if source == 'gpsLocation' and phone else 'comma'
    if phone and entry(field(sm, 'updated'), 'gpsLocation') is True:
      self.phone_fix = received(sm, 'gpsLocation'), {**location(sm, 'gpsLocation', self.source == 'phone'), 'delay': phone_delay(sm)}
    if entry(field(sm, 'updated'), 'managerState') is True:
      self.processes, self.processes_time = gps_processes(entry(sm, 'managerState')), received(sm, 'managerState')
      self.phone_process = gps_processes(entry(sm, 'managerState'), (PHONE_PROCESS,))[PHONE_PROCESS]
    if entry(field(sm, 'updated'), 'ubloxGnss') is True:
      # ubloxGnss carries reports of several kinds, and the SubMaster only keeps the last message: each of these is from
      # the last report of its kind
      gnss = entry(sm, 'ubloxGnss')
      self.ublox_time = received(sm, 'ubloxGnss')
      kind = name_of(lambda: gnss.which())
      if kind == 'measurementReport':
        self.satellites, self.satellites_time = known(field(field(gnss, kind), 'numMeas'), int), self.ublox_time
      elif kind == 'hwStatus':
        hardware = field(gnss, kind)
        self.antenna = name_of(lambda: gnss.hwStatus.aStatus)
        self.hardware = {'antenna': self.antenna, 'antennaPower': name_of(lambda: gnss.hwStatus.aPower),
                         'noise': known(field(hardware, 'noisePerMS'), int), 'gain': known(field(hardware, 'agcCnt'), int),
                         'interference': known(field(hardware, 'jamInd'), int)}
        self.hardware_time = self.ublox_time

  def state(self, started: bool | None, ublox_available: bool | None, phone_gps: bool = False, phone_status=None) -> dict:
    """The details, and with phone GPS on (phone_gps), the phone's too: phone_status is what phonegpsd last wrote."""
    now = time.monotonic()
    details = {'started': started, 'ubloxAvailable': ublox_available, 'processes': self.processes, 'processesAge': age(now, self.processes_time),
               **{service: {**message, 'age': age(now, then)} for service, (then, message) in self.locations.items()},
               'ubloxGnss': {'seen': self.ublox_time is not None, 'age': age(now, self.ublox_time), 'satellites': self.satellites,
                             'satellitesAge': age(now, self.satellites_time), 'antenna': self.antenna,
                             'hardware': self.hardware, 'hardwareAge': age(now, self.hardware_time)}}
    if phone_gps:
      fix = None if self.phone_fix is None else {**self.phone_fix[1], 'age': age(now, self.phone_fix[0])}
      details['phone'] = {'process': self.phone_process, 'status': phone_state(phone_status), 'fix': fix, 'source': self.source}
    return {**details, 'summary': gps_summary(details)}


def duration(seconds: float) -> str:
  """seconds in words: 0.4 s, 25 s, 12 min or 3 h."""
  if seconds < 10:
    return f'{seconds:.1f} s'
  if seconds < 120:
    return f'{seconds:.0f} s'
  if seconds < 7200:
    return f'{seconds / 60:.0f} min'
  return f'{seconds / 3600:.0f} h'


def length(meters: float) -> str:
  return f'{meters:.0f} m' if meters < 1000 else f'{meters / 1000:.0f} km'


def plural(count: int, noun: str) -> str:
  return f'{count} {noun}' + ('' if count == 1 else 's')


def stopped(name: str, process: dict | None) -> str:
  """Why a GPS process that should run doesn't, in words."""
  if process is None:
    return f"{name} isn't in the process list"
  code = process['exitCode']
  if code is None:
    return f'{name} stopped'
  # multiprocessing gives a process that a signal ended the signal's number, negated
  return f'{name} was killed by signal {-code}' if code < 0 else f'{name} stopped with exit code {code}'


def processes_words(processes: dict[str, dict | None] | None, names: tuple[str, ...]) -> str:
  """Whether the manager runs these processes, in words."""
  if processes is None:  # no managerState yet
    return 'process state unknown'
  if all(processes[name] is not None and processes[name]['running'] for name in names):
    return 'running'
  # the manager never restarts a process that ended: until the car is turned off, it's one that should run and doesn't
  ended = [stopped(name, process) for name in names if (process := processes[name]) is None or (process['shouldBeRunning'] and not process['running'])]
  return ', '.join(['not running', *ended])


def receiver_words(details: dict, receiver: str) -> list[str]:
  """What a GPS receiver is doing, in words: whether its processes run, when its last message came, and what it said."""
  names, service = RECEIVERS[receiver]
  message, gnss = details[service], details['ubloxGnss']
  ublox = receiver == 'u-blox'  # only ubloxd reports satellites and the antenna: qcomgpsd's satelliteCount is always 0
  words = [processes_words(details['processes'], names)]
  if message['age'] is not None:
    words.append(f"last message {duration(message['age'])} ago")
  elif ublox and gnss['age'] is not None:  # ubloxd decodes data from the chip, but no position
    words.append(f"no position messages yet, but data {duration(gnss['age'])} ago")
  else:
    words.append('no messages yet')

  if message['hasFix'] is False:
    words.append('no fix yet')
  elif message['hasFix'] and message['used']:
    words.append('has a fix')
  elif message['hasFix'] and message['valid'] and (details.get('phone') or {}).get('source') == 'phone' and (message['age'] or 0) < 2:
    words.append("has a fix, but navigation uses the phone's")  # while the phone has a fresh one: only with phone GPS on
  elif message['hasFix']:  # latest_gps_source takes a fix only from a valid message under 2 s old
    words.append("has a fix, but it's marked invalid" if message['valid'] is False else "has a fix, but it's too old to use")

  if ublox and message['satelliteCount'] is not None:
    words.append(f"{plural(message['satelliteCount'], 'satellite')} used" + ('' if gnss['satellites'] is None else f", {gnss['satellites']} heard"))
  elif ublox and gnss['satellites'] is not None:
    words.append(f"{plural(gnss['satellites'], 'satellite')} heard")
  if (message['horizontalAccuracy'] or 0) > 0:
    words.append(f"accuracy {length(message['horizontalAccuracy'])}")
  elif (message['verticalAccuracy'] or 0) > 0:  # all that qcomgpsd reports
    words.append(f"vertical accuracy {length(message['verticalAccuracy'])}")
  return words


def hardware_words(gnss: dict) -> str | None:
  """The u-blox's own hardware report in words, to tell a chip that hears no satellites because of its antenna (not
  connected, short-circuited, not powered: a weak signal also turns its gain all the way up) from one that is drowned out
  by interference, or simply has no sky: its antenna check and power, interference, noise level and gain."""
  hardware = gnss['hardware']
  if hardware is None:
    return None
  words = [ANTENNA.get(hardware['antenna'], 'antenna check unknown')]
  if hardware['antennaPower'] in ANTENNA_POWER:
    words.append(ANTENNA_POWER[hardware['antennaPower']])
  if hardware['interference'] is not None:
    level = 'low' if hardware['interference'] < 50 else 'medium' if hardware['interference'] < 150 else 'high'
    words.append(f"interference {level} ({hardware['interference']} of 255)")
  if hardware['noise'] is not None:
    words.append(f"noise level {hardware['noise']}")
  if hardware['gain'] is not None:
    words.append(f"gain {round(100 * hardware['gain'] / AGC_FULL_SCALE)}%")
  if gnss['hardwareAge'] is not None:
    words.append(f"reported {duration(gnss['hardwareAge'])} ago")
  return 'GPS chip: ' + ' · '.join(words)


def heard_from(details: dict, receiver: str) -> bool:
  """Whether a GPS receiver's processes run or should, or it has sent anything."""
  names, service = RECEIVERS[receiver]
  processes = details['processes'] or {}
  runs = any(processes.get(name) and (processes[name]['running'] or processes[name]['shouldBeRunning']) for name in names)
  return bool(runs or details[service]['seen'] or (receiver == 'u-blox' and details['ubloxGnss']['seen']))


def phone_state(status) -> dict | None:
  """PhoneGpsStatus as the page shows it, else None: never anything but its known words and an address and port."""
  if not isinstance(status, dict) or status.get('link') not in PHONE_LINKS or (status.get('data') not in PHONE_DATA and
                                                                                status.get('data') not in (None, 'fixes')):
    return None
  host, port = status.get('host'), known(status.get('port'), int)
  return {'host': host if isinstance(host, str) and device_host(host) else None, 'port': port, 'link': status['link'], 'data': status.get('data'),
          'clock': known(status.get('clock'), bool)}


def phone_delay(sm) -> float | None:
  """How long before it arrived the phone's last fix was taken, which navd counts its age from (fix_delay), else None."""
  try:
    return known(fix_delay(sm, 'gpsLocation'), float)
  except Exception:  # a message without the fields: never one of phonegpsd's
    return None


def phone_words(details: dict) -> list[str]:
  """The phone GPS's line and navigation's source, in words: whether phonegpsd runs, how it's linked to the phone, what
  comes in, and the phone's last fix."""
  phone = details['phone']
  process, status, fix = phone['process'], phone['status'], phone['fix']
  words = []
  if details['ubloxAvailable'] is False:
    words.append("not on this device: it needs the comma 4's u-blox GPS")
  elif details['started'] is False:
    words.append('off while the car is off')
  elif process is not None and not process['running']:
    words.append(processes_words({PHONE_PROCESS: process}, (PHONE_PROCESS,)))
  elif status is not None:
    words.append(PHONE_LINKS[status['link']].format(host=status['host'] or 'unknown', port=status['port'] or 'unknown'))
    if status['data'] is None:
      words.append('no data from the phone' + (': is the app running?' if status['link'] == 'connected' else ''))
    elif status['data'] != 'fixes':
      words.append(PHONE_DATA[status['data']])
  if fix is not None and fix['age'] is not None:
    words.append(f"last fix {duration(fix['age'])} ago")
    # how long before it arrived it was taken, which navigation adds to its age: told only while the two clocks agree
    clock = None if status is None else status['clock']
    if clock is False:
      words.append("the phone's clock differs from the comma's, so the time its fixes take to arrive isn't allowed for")
    elif clock and (fix['delay'] or 0) >= .05:
      words.append(f"taken {duration(fix['delay'])} before it arrived")
    if (fix['horizontalAccuracy'] or 0) > 0:
      words.append(f"accuracy {length(fix['horizontalAccuracy'])}")
    if fix['satelliteCount']:  # iOS tells apps no satellites: the app's own count
      words.append(f"the app reports {plural(fix['satelliteCount'], 'satellite')}")
  elif not words:
    words.append('no fix from the phone yet')
  sources = {'phone': "Navigation uses the phone's GPS", 'comma': "Navigation uses the comma's own GPS"}
  return ['Phone GPS: ' + ' · '.join(words), sources.get(phone['source'] or '', 'Navigation has no GPS fix right now')]


def gps_summary(details: dict) -> list[str]:
  """The GPS details in plain words, a line each: whether the car is on, then what the GPS receiver is doing."""
  lines = []
  if details['started'] is not None:
    lines.append('Car on' if details['started'] else 'Car off: the GPS only runs while the car is on')
  if details['ubloxAvailable'] is not None:  # which receiver the manager found on the device
    receivers = ['u-blox' if details['ubloxAvailable'] else 'Quectel modem']
  else:
    receivers = [receiver for receiver in RECEIVERS if heard_from(details, receiver)]
  lines += [f'GPS receiver ({receiver}): ' + ' · '.join(receiver_words(details, receiver)) for receiver in receivers]
  if 'u-blox' in receivers and (hardware := hardware_words(details['ubloxGnss'])) is not None:
    lines.append(hardware)
  if not receivers:
    lines.append(f"GPS receiver: {processes_words(details['processes'], GPS_PROCESSES)} · no messages yet")
  if 'phone' in details:
    lines += phone_words(details)
  return lines


class NavWeb:
  def __init__(self, params: Params | None = None):
    self.params = params if params is not None else Params()
    self.places_lock = threading.Lock()  # for reading the saved places, changing them and writing them back
    self.lock = threading.Lock()
    self.position: tuple[float, float] | None = None  # (latitude, longitude)
    self.instruction: dict | None = None
    self.gps = GpsDetails()
    self.updates = NavUpdate(self.params)
    self.drives = NavDrives(self.updates.paired, self.updates.parked)
    self.summaries = NavSummary(self.updates.parked)
    self.reports = NavReports(self.params, self.updates.paired)
    self.map = NavMap(self.params, self.updates.paired, lambda: last_gps_position(self.params))

  def update(self, sm) -> None:
    source = latest_gps_source(sm)
    instruction = sm['navInstruction'] if sm.alive['navInstruction'] and sm.valid['navInstruction'] else None
    with self.lock:
      self.position = (sm[source].latitude, sm[source].longitude) if source is not None else None
      self.instruction = None if instruction is None else {
        'text': instruction.maneuverPrimaryText, 'distance': instruction.maneuverDistance,
        'distanceRemaining': instruction.distanceRemaining, 'timeRemaining': instruction.timeRemaining,
        'type': instruction.maneuverType, 'modifier': instruction.maneuverModifier,
      }
      self.gps.update(sm, source)
    self.reports.update(sm)
    self.map.update(sm, source)

  def token(self) -> str:
    return (self.params.get("MapboxToken") or '').strip()

  def flag(self, key: str) -> bool | None:
    """A boolean param, else None: unset or unreadable."""
    return known(self.param(key), bool)

  def param(self, key: str):
    """A param, else None: unset or unreadable."""
    try:
      return self.params.get(key)
    except Exception:  # a key this build doesn't have
      return None

  def near(self) -> tuple[float, float] | None:
    """Where to search near: the live GPS fix, else the last one saved, so that searches offroad are local too."""
    with self.lock:
      position = self.position
    return position if position is not None else last_gps_position(self.params)

  def state(self) -> dict:
    token = self.token()
    # the manager writes both: IsOffroad when the car turns on or off, and UbloxAvailable for whether the device has a u-blox
    offroad, ublox_available = self.flag("IsOffroad"), self.flag("UbloxAvailable")
    phone_gps = self.flag("PhoneGps") is True
    phone_status = self.param("PhoneGpsStatus") if phone_gps else None
    with self.lock:
      return {'destination': self.params.get("NavDestination"), 'navigationEnabled': self.params.get_bool("NavigationEnabled"),
              'isMetric': self.params.get_bool("IsMetric"), 'tokenHint': f'…{token[-4:]}' if token else '',
              'places': self.places(), 'gps': self.position is not None, 'instruction': self.instruction,
              'gpsDetails': self.gps.state(None if offroad is None else not offroad, ublox_available, phone_gps, phone_status)}

  def places(self) -> dict:
    """The saved places: home and work, each None until it's set, and the last destinations, newest first."""
    saved = self.param("NavPlaces")
    saved = saved if isinstance(saved, dict) else {}
    recent = saved.get('recent')
    return {**{slot: saved.get(slot) for slot in SLOTS}, 'recent': recent if isinstance(recent, list) else []}

  def remember(self, place: dict) -> None:
    with self.places_lock:
      places = self.places()
      others = [p for p in places['recent'] if p['place_name'] != place['place_name']]
      places['recent'] = [place, *others][:MAX_RECENT]
      self.params.put("NavPlaces", places, block=True)

  def find(self, query: str, near: tuple[float, float] | None, live: bool = False) -> list[dict]:
    """Places matching query. In Israel OpenStreetMap's first, and Mapbox's after them; live, as it's typed, only the first."""
    token = self.token()
    if not (in_israel(*near) if near is not None else re.search('[א-ת]', query)):
      return geocode(query, token, near) if token and not live else []
    places: list[dict] = []
    error = None
    try:
      places = search_israel(query, near)
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
      cloudlog.error(f"navweb: search failed: {type(e).__name__}")
      error = e if isinstance(e, requests.RequestException) else None
    if token and not live:
      try:
        places += geocode(query, token, near)
      except requests.RequestException as e:
        cloudlog.error(f"navweb: geocoding failed: {type(e).__name__}")
        error = e
    if not places and error is not None and not live:
      raise error
    return without_repeats(places)

  def search(self, body: dict) -> tuple[int, dict]:
    """Places to pick from for an address, a name, a map link or coordinates. live: the text is still being typed."""
    query = str(body.get('query', '')).strip()
    if not query:
      return 400, {'error': 'Type an address to search for'}
    near = self.near()
    if LINK.search(query) or coordinates_in(query):
      status, payload = self.read_text(query)
      if status != 200:
        return status, payload
      places = payload['places']
    else:
      israel = in_israel(*near) if near is not None else re.search('[א-ת]', query)
      if not (israel or self.token()):
        return 400, {'error': NO_TOKEN}
      places = self.find(query, near, live=body.get('live') is True)
    if near is not None:
      places = [{**place, 'distance': distance_between(near, (place['latitude'], place['longitude']))} for place in places]
    return 200, {'places': places[:MAX_PLACES]}

  def read_text(self, text: str) -> tuple[int, dict]:
    """The place in a pasted map link or coordinates, or the places to pick from for a link that only names one."""
    try:
      place = place_from_text(text)
    except (requests.RequestException, LinkError) as e:
      cloudlog.error(f"navweb: could not open a link: {type(e).__name__}")
      return 502, {'error': OFFLINE if isinstance(e, requests.ConnectionError) else LINK_FAILED}
    if place.coordinates is not None:
      latitude, longitude = place.coordinates
      name = place.name or (address_near(latitude, longitude) if in_israel(latitude, longitude) else '') or f'{latitude:.5f}, {longitude:.5f}'
      return 200, {'places': [{'latitude': latitude, 'longitude': longitude, 'place_name': name}], 'exact': True}
    if place.query:
      return self.look_up(place.query)
    return 400, {'error': NO_COORDINATES}

  def look_up(self, text: str) -> tuple[int, dict]:
    """Places to pick from for a link that names its place without coordinates. The destination stays as it is."""
    near = self.near()
    if not (self.token() or (in_israel(*near) if near is not None else re.search('[א-ת]', text))):
      return 400, {'error': NO_TOKEN_LINK}
    places = self.find(text, near)
    address = text.partition(',')[2].strip()
    if not places and address:
      # Mapbox has addresses but not businesses, so "Costco Wholesale, 1600 El Camino Real, ..." is found by its address
      places = self.find(address, near)
    return 200, {'places': places}

  @staticmethod
  def read_place(body: dict) -> dict | None:
    """The place in a request's body, else None: without valid coordinates."""
    latitude, longitude = float(body['latitude']), float(body['longitude'])
    if not valid_coordinates(latitude, longitude):
      return None
    place = {'latitude': latitude, 'longitude': longitude, 'place_name': str(body.get('place_name', ''))[:200] or f'{latitude:.5f}, {longitude:.5f}'}
    return place | {key: str(body[key])[:200] for key in ('name', 'detail') if body.get(key)}

  def set_destination(self, body: dict) -> tuple[int, dict]:
    if 'text' in body:
      status, payload = self.read_text(str(body['text']))
      if status != 200 or not payload.get('exact'):
        return status, payload
      body = payload['places'][0]
    place = self.read_place(body)
    if place is None:
      return 400, {'error': 'Invalid coordinates'}
    self.params.put("NavDestination", {key: place[key] for key in ('latitude', 'longitude', 'place_name')}, block=True)
    self.remember(place)
    return 200, self.state()

  def save_place(self, body: dict) -> tuple[int, dict]:
    """Keep a place as home or work."""
    place = self.read_place(body)
    if place is None or body.get('slot') not in SLOTS:
      return 400, {'error': 'Invalid place'}
    with self.places_lock:
      self.params.put("NavPlaces", self.places() | {body['slot']: place}, block=True)
    return 200, self.state()

  def forget_place(self, body: dict) -> tuple[int, dict]:
    """Remove a place from the last destinations."""
    with self.places_lock:
      places = self.places()
      places['recent'] = [p for p in places['recent'] if p['place_name'] != body['place_name']]
      self.params.put("NavPlaces", places, block=True)
    return 200, self.state()

  def clear_destination(self, _body: dict) -> tuple[int, dict]:
    self.params.remove("NavDestination")
    return 200, self.state()

  def set_token(self, body: dict) -> tuple[int, dict]:
    token = body.get('token')
    if not isinstance(token, str):  # a request without a token never removes the saved one
      return 400, {'error': 'Missing token'}
    if token.strip():
      self.params.put("MapboxToken", token.strip(), block=True)
    else:
      self.params.remove("MapboxToken")
    return 200, self.state()


class HeaderReader(io.BufferedIOBase):
  """A request's file for the stdlib to read its headers from: raises once they pass MAX_HEADERS bytes, answered with 431."""

  def __init__(self, rfile):
    self.rfile = rfile
    self.left = MAX_HEADERS

  def readline(self, size: int | None = -1, /) -> bytes:
    line = self.rfile.readline(self.left + 1 if size is None or size < 0 else min(size, self.left + 1))
    self.left -= len(line)
    if self.left < 0:
      raise http.client.HTTPException(f'request headers over {MAX_HEADERS} bytes')
    return line


def make_handler(navweb: NavWeb):
  routes = {'/api/search': navweb.search, '/api/destination': navweb.set_destination,
            '/api/clear': navweb.clear_destination, '/api/token': navweb.set_token,
            '/api/save': navweb.save_place, '/api/forget': navweb.forget_place}

  class Handler(BaseHTTPRequestHandler):
    timeout = 10  # seconds a read or write may stall, so that a stalled client can't hold its thread forever

    def parse_request(self):
      # the stdlib reads the headers in here, before do_GET or do_POST could refuse them
      rfile, self.rfile = self.rfile, HeaderReader(self.rfile)
      try:
        return super().parse_request()
      finally:
        self.rfile = rfile

    def send(self, status: int, body: bytes, content_type: str, headers: dict[str, str] | None = None, cache: str = 'no-store') -> None:
      self.send_response(status)
      self.send_header('Content-Type', content_type)
      self.send_header('Content-Length', str(len(body)))
      self.send_header('Cache-Control', cache)
      for name, value in (headers or {}).items():
        self.send_header(name, value)
      self.end_headers()
      self.wfile.write(body)

    def send_json(self, status: int, payload: dict, headers: dict[str, str] | None = None) -> None:
      self.send(status, json.dumps(payload).encode(), 'application/json', headers)

    def refusal(self) -> tuple[int, dict] | None:
      """The answer for a request to refuse before reading it, else None."""
      host = self.headers.get('Host', '')
      # a page on another site can rebind its DNS name to this device to read and post as the same origin, but the
      # browser still sends that name as the Host
      if not device_host(host):
        return 421, {'error': "Open this page at the device's IP address"}
      origin = self.headers.get('Origin')
      if origin is not None and origin.partition('://')[2].lower() != host.lower():
        return 403, {'error': 'Requests from other sites are not allowed'}
      if 'Transfer-Encoding' in self.headers:  # the body is never decoded from chunks here, so it would be misread
        return 501, {'error': 'Chunked requests are not supported'}
      return None

    def do_GET(self):
      if (refusal := self.refusal()) is not None:
        return self.send_json(*refusal)
      if self.path == '/':
        self.send(200, PAGE.encode(), 'text/html; charset=utf-8')
      elif self.path == '/api/state':
        self.send_json(200, navweb.state())
      elif self.path == '/api/update':
        self.send_json(*navweb.updates.get(self.headers.get('Cookie')))
      elif self.path == navweb.reports.PATH:
        self.send_json(*navweb.reports.get(self.headers.get('Cookie')))
      elif self.path == '/api/drives' or DRIVE_PATH.fullmatch(self.path) or SUMMARY_PATH.fullmatch(self.path):
        self.send_drives()
      elif self.path == '/map':
        self.send(200, MAP_PAGE.encode(), 'text/html; charset=utf-8')
      elif self.path in navweb.map.PATHS:
        with navweb.lock:
          instruction = navweb.instruction
        self.send_json(*navweb.map.get(self.path, self.headers.get('Cookie'), instruction))
      elif (found := navweb.map.file(self.path)) is not None:
        if 'gzip' not in self.headers.get('Accept-Encoding', ''):  # every browser takes it, and only that is kept
          return self.send_json(406, {'error': 'Only served compressed'})
        # the version is in the path, so a browser never has to ask for these again
        self.send(200, found[0], found[1], {'Content-Encoding': 'gzip'}, cache='public, max-age=31536000, immutable')
      else:
        self.send_json(404, {'error': 'Not found'})

    def send_drives(self) -> None:
      drives = navweb.drives
      if not drives.paired(self.headers.get('Cookie')):
        return self.send_json(401, {'error': NOT_PAIRED})
      if not drives.parked():
        return self.send_json(409, {'error': NOT_PARKED})
      if self.path == '/api/drives':
        return self.send_json(200, drives.get())
      if (summary := SUMMARY_PATH.fullmatch(self.path)) is not None:
        return self.send_json(*navweb.summaries.get(summary[1]))
      if not drives.lock.acquire(blocking=False):
        return self.send_json(409, {'error': ONE_AT_A_TIME})
      try:
        match = DRIVE_PATH.fullmatch(self.path)
        found = drives.find(match[1], match[2])
        if not found:
          return self.send_json(404, {'error': NO_DRIVE})
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-tar')
        self.send_header('Content-Length', str(tar_size(found)))  # so a download that was cut off never looks complete
        self.send_header('Content-Disposition', f'attachment; filename="{self.path.rpartition("/")[2]}"')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if not drives.send(found, self.wfile.write, lambda seconds: self.server.keep_open(self.connection, seconds)):
          cloudlog.warning("navweb: a drive download was stopped")
      except OSError as e:  # the client left, or the file is gone: the headers are out, so only closing tells
        cloudlog.warning(f"navweb: a drive download failed: {type(e).__name__}")
      finally:
        drives.lock.release()

    def do_POST(self):
      if (refusal := self.refusal()) is not None:
        return self.send_json(*refusal)
      # Requiring JSON makes browsers preflight requests from other sites, which this server never allows
      if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
        return self.send_json(415, {'error': 'Expected JSON'})
      length = self.headers.get('Content-Length')
      if length is None:
        return self.send_json(411, {'error': 'Content-Length required'})
      if not (length.isascii() and length.isdigit()):  # isdigit() alone passes digits like '²', which int() rejects
        return self.send_json(400, {'error': 'Invalid Content-Length'})
      if len(length) > 9 or int(length) > MAX_BODY:  # int() also rejects thousands of digits
        return self.send_json(413, {'error': 'Request too large'})
      if self.path not in routes and self.path not in navweb.updates.routes and self.path not in ('/api/pair', navweb.reports.PATH):
        return self.send_json(404, {'error': 'Not found'})
      try:
        body = json.loads(self.rfile.read(int(length)) or b'{}')
        if self.path == '/api/pair':
          return self.send_json(*navweb.updates.pair(body if isinstance(body, dict) else {}))
        if self.path == navweb.reports.PATH:
          return self.send_json(*navweb.reports.post(body if isinstance(body, dict) else {}, self.headers.get('Cookie')))
        if self.path in navweb.updates.routes:
          return self.send_json(*navweb.updates.post(self.path, self.headers.get('Cookie')))
        status, payload = routes[self.path](body if isinstance(body, dict) else {})
      except requests.RequestException as e:
        # requests exceptions contain the URL, and with it the access token; keep it out of logs
        cloudlog.error(f"navweb: request failed: {type(e).__name__}")
        status, payload = 502, {'error': mapbox_error(e)}
      except (ValueError, KeyError, TypeError, OverflowError):  # OverflowError: float() of a JSON integer too big for a float
        status, payload = 400, {'error': 'Invalid request'}
      self.send_json(status, payload)

    def log_message(self, format, *args):  # noqa: A002  # stdlib override
      pass

  return Handler


class Server(ThreadingHTTPServer):
  """Serves the page over Wi-Fi and to the device itself, with at most MAX_CONNECTIONS open at once, each for at most
  MAX_CONNECTION_TIME.

  Each connection holds a thread and its buffers, and navweb runs onroad beside the driving processes.
  """

  def __init__(self, *args, **kwargs):
    self.lock = threading.Lock()
    self.deadlines: dict[socket.socket, float] = {}  # each open connection: when it's cut off
    super().__init__(*args, **kwargs)

  def verify_request(self, request, client_address) -> bool:
    # before anything is kept for it, so that a refused connection costs nothing
    try:
      local_address = request.getsockname()[0]
    except OSError:  # the client left already
      return False
    if not serves(local_address):
      return False  # serve_forever closes it at once
    with self.lock:
      if len(self.deadlines) >= MAX_CONNECTIONS:
        return False  # serve_forever closes it at once
      self.deadlines[request] = time.monotonic() + MAX_CONNECTION_TIME
      return True

  def shutdown_request(self, request) -> None:
    with self.lock:  # forgotten before it's closed, so that service_actions never shuts down a reused descriptor
      self.deadlines.pop(request, None)
    super().shutdown_request(request)

  def keep_open(self, connection: socket.socket, seconds: float) -> None:
    """More time for a connection that's making progress"""
    with self.lock:
      if connection in self.deadlines:
        self.deadlines[connection] = max(self.deadlines[connection], time.monotonic() + seconds)

  def service_actions(self) -> None:
    # serve_forever calls this at least every 0.5 s. The handler's timeout restarts with every byte it reads, so alone it
    # never drops a client that keeps sending a byte at a time.
    now = time.monotonic()
    with self.lock:
      for connection, deadline in self.deadlines.items():
        if now > deadline:
          try:
            connection.shutdown(socket.SHUT_RDWR)  # its handler's reads end and its writes fail
          except OSError:  # not connected: the client left, or it was cut off already
            pass

  def handle_error(self, request, client_address) -> None:
    if not isinstance(sys.exception(), ConnectionError):  # a client that left or was cut off: nothing to report
      super().handle_error(request, client_address)


PAGE = page(ERRORS_HE | UPDATE_ERRORS_HE | DRIVES_ERRORS_HE | REPORTS_ERRORS_HE)


def main():
  navweb = NavWeb()
  server = Server(('0.0.0.0', PORT), make_handler(navweb))
  threading.Thread(target=server.serve_forever, daemon=True).start()
  cloudlog.warning(f"navweb serving on port {PORT}")

  sm = messaging.SubMaster(SERVICES)
  while True:
    sm.update(1000)
    navweb.update(sm)


if __name__ == "__main__":
  main()
