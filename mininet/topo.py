from mininet.topo import Topo

DEFAULT_TOPOLOGY = {
    "switches": [
        {"name": "s1"},
        {"name": "s2"},
        {"name": "s3"},
    ],
    "hosts": [
        {"name": "h1", "ip": "10.0.0.1/8"},
        {"name": "h2", "ip": "10.0.0.2/8"},
        {"name": "h3", "ip": "10.0.0.3/8"},
    ],
    "links": [
        {"src": "h1", "dst": "s1"},
        {"src": "h2", "dst": "s2"},
        {"src": "h3", "dst": "s3"},
        {"src": "s1", "dst": "s2"},
        {"src": "s2", "dst": "s3"},
    ],
}


def build_topo(spec):
    """根据 spec 动态构建拓扑，spec 格式与 DEFAULT_TOPOLOGY 一致。"""

    class DynamicTopo(Topo):
        def build(self):
            for sw in spec.get("switches", []):
                self.addSwitch(sw["name"])

            for host in spec.get("hosts", []):
                self.addHost(host["name"], ip=host.get("ip") or None)

            for link in spec.get("links", []):
                self.addLink(link["src"], link["dst"])

    return DynamicTopo()
