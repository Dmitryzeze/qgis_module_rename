def classFactory(iface):
    from .plugin import LayerRenamerPlugin

    return LayerRenamerPlugin(iface)
