"""Validate the loop-free topology supported by the learning switch controller."""

import ipaddress
import re


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ValueError("拓扑必须是 JSON 对象")
    switches, hosts, links = (spec.get(k, []) for k in ("switches", "hosts", "links"))
    if not all(isinstance(v, list) for v in (switches, hosts, links)):
        raise ValueError("switches/hosts/links 必须是数组")
    if not 1 <= len(switches) <= 12 or not 1 <= len(hosts) <= 12:
        raise ValueError("实验拓扑需要 1–12 台交换机和 1–12 台主机")
    names, switch_names, addresses = set(), set(), set()
    for items, is_switch in ((switches, True), (hosts, False)):
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("节点必须是对象")
            name = item.get("name")
            pattern = r"s[1-9][0-9]{0,5}" if is_switch else r"[A-Za-z][A-Za-z0-9_]{0,9}"
            if not isinstance(name, str) or not re.fullmatch(pattern, name) or name in names:
                raise ValueError(f"节点名无效或重复：{name}；交换机使用 s1、s2 等名称")
            names.add(name)
            if is_switch:
                switch_names.add(name)
            else:
                try:
                    address = ipaddress.ip_interface(item.get("ip", ""))
                except ValueError as exc:
                    raise ValueError(f"主机 {name} 需要有效 IPv4 地址与前缀") from exc
                if address.version != 4 or str(address.ip) in addresses:
                    raise ValueError(f"主机地址重复或不是 IPv4：{name}")
                addresses.add(str(address.ip))
    parent = {name: name for name in names}

    def root(name):
        while parent[name] != name:
            name = parent[name]
        return name

    pairs, host_degree = set(), {}
    for link in links:
        if not isinstance(link, dict):
            raise ValueError("链路必须是对象")
        src, dst = link.get("src"), link.get("dst")
        if not isinstance(src, str) or not isinstance(dst, str) or src not in names or dst not in names:
            raise ValueError(f"链路引用未知节点：{src}-{dst}")
        pair = tuple(sorted((src, dst)))
        if src == dst or pair in pairs:
            raise ValueError("不支持自身连接或重复链路")
        if src not in switch_names and dst not in switch_names:
            raise ValueError("主机必须连接交换机")
        for name in (src, dst):
            if name not in switch_names:
                host_degree[name] = host_degree.get(name, 0) + 1
                if host_degree[name] > 1:
                    raise ValueError("当前主机仅支持一个交换机接入端口")
        if root(src) == root(dst):
            raise ValueError("当前学习交换控制器不支持环形拓扑，请保持无环连接")
        parent[root(src)] = root(dst)
        pairs.add(pair)
