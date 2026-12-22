import ipaddress


def parse(text):
    networks = []
    for entry in (text or "").replace(",", " ").split():
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            raise ValueError(entry) from None
    return networks


def parse_address(raw):
    try:
        address = ipaddress.ip_address((raw or "").strip())
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def matches(text, raw_ip):
    networks = parse(text)
    if not networks:
        return True
    address = parse_address(raw_ip)
    if address is None:
        return False
    return any(address in network for network in networks)
