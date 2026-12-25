def classFactory(iface):
    from .plugin import KBPlugin
    return KBPlugin(iface)
