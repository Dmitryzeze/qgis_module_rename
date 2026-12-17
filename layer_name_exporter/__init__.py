def classFactory(iface):
    from .plugin import LayerNameExporterPlugin

    return LayerNameExporterPlugin(iface)
