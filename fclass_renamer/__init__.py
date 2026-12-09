def classFactory(iface):
    from .plugin import FclassRenamerPlugin

    return FclassRenamerPlugin(iface)
