"""SEED service and standalone Python clients for a shared game world."""

__all__ = ['EmuVistaSimServer', 'EmuVistaSim']


def __getattr__(name):
    # Windows runs the UE bridge and map utilities without a SEED installation.
    if name in __all__:
        from .layer import EmuVistaSimServer, EmuVistaSim
        return {'EmuVistaSimServer': EmuVistaSimServer, 'EmuVistaSim': EmuVistaSim}[name]
    raise AttributeError(name)
