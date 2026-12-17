def classFactory(iface):
    from .plugin import StyleApplierPlugin

    return StyleApplierPlugin(iface)
