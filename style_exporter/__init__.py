def classFactory(iface):
    from .plugin import StyleExporterPlugin

    return StyleExporterPlugin(iface)
