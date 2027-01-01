"""Núcleo numérico Python de orbit_calc."""
# No permitir que Astropy consulte IERS o servidores de segundos intercalares
# implícitamente durante las efemérides. Actualizar astropy-iers-data de manera
# explícita; las predicciones de orientación antiguas se advierten al usarlas.
from astropy.utils import iers as _iers
_iers.conf.auto_download = False
_iers.conf.auto_max_age = None
from .sistema import sistema, EPOCA_INICIAL
from .colocacion import colocacion_nb_adap, Parametros
from .efemerides import calcular_efemerides, leer_asteroides_mat, Elementos, Efemerides
from .kepler import kepler2vector
from .jpl import JPL, GM_DE440
from .integradores import ParametrosDOP853, integrar_asteroides
from .efemerides_jpl import calcular_efemerides_jpl, EfemeridesJPL

from .mpcorb import leer_elementos_mpcorb, bloques_mpcorb, convertir_mpcorb
from .observatorios import Observatorio, actualizar_catalogo_mpc
from .observacional import calcular_tabla_observacional
from .marcos import MARCOS, transformar_cartesianas
from .filtro import FiltrosCatalogo, FiltrosCielo, SolicitudFiltro, calcular_filtro
from .clones import consultar_covarianza, interpretar_covarianza, generar_clones, opciones_estados
from .incertidumbre import calcular_incertidumbre_lineal, generar_clones_cartesianos, semiejes_cielo

from .marsden import Marsden, aceleracion_marsden, ley_actividad
from .cometas import ElementosCometa, cometa2vector, cargar_cometas, seleccionar_cometas, actualizar_cometas
