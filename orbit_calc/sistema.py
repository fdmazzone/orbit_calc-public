"""Modelo newtoniano baricéntrico de sistema.m (UA, días, GM en UA³/día²)."""
from dataclasses import dataclass
import numpy as np

EPOCA_INICIAL = 2460676.5  # 2025-01-01; valor numérico de sistema.m
NOMBRES = ("Sol", "Mercurio", "Venus", "Tierra", "Luna", "Marte",
           "Júpiter", "Saturno", "Urano", "Neptuno")
_GMS = .01720209895**2
_GMSB, _GMem = 328900.5614, 81.30056
GM = _GMS * np.array([
    1, 1/6023600, 1/408523.71, 1/_GMSB/(1+1/_GMem),
    1/_GMSB/(1+_GMem), 1/3098708, 1/1047.3486,
    1/3497.898, 1/22902.98, 1/19412.24,
])

_POS = np.array([
    [3.930336148500469E-01, -1.666347517169735E-01, 2.248723485902817E-02],
    [4.476881591494200E-01, 5.573055222132830E-01, -1.826185079464067E-02],
    [-1.844140472974828E-01, 9.620722382946830E-01, 1.284152186349546E-04],
    [-1.833976400460970E-01, 9.597406297973671E-01, -7.656158369160637E-05],
    [-5.274164728925161E-01, 1.520324019719684E+00, 4.493510749539490E-02],
    [1.050302939252324E+00, 4.966541604941111E+00, -4.409855432676144E-02],
    [9.455336665176439E+00, -1.769525277925947E+00, -3.456968909591847E-01],
    [1.109789820880128E+01, 1.608957335509925E+01, -8.401882312746477E-02],
    [2.987419674943718E+01, -6.390985521271113E-01, -6.753202855837556E-01],
])

_VEL = np.array([
    [5.031590985068973E-03, -2.474711985703500E-02, -2.483041558403887E-03],
    [-1.579911349143828E-02, 1.260639609552168E-02, 1.085100185838057E-03],
    [-1.719757779305811E-02, -3.197199735579798E-03, -1.122400455364092E-07],
    [-1.665894263813620E-02, -2.939328757640840E-03, 2.202871757477526E-05],
    [-1.270467411479051E-02, -3.342506132664880E-03, 2.416611203585337E-04],
    [-7.469111612367896E-03, 1.920799528808175E-03, 1.591398359241618E-04],
    [7.165415690664376E-04, 5.471430990255198E-03, -1.233522942159990E-04],
    [-3.266567450208665E-03, 2.049861782622937E-03, 4.996819331008718E-05],
    [4.657674111212642E-05, 3.156723229456242E-03, -6.648766294387875E-05],
])


@dataclass(frozen=True)
class Sistema:
    """Estado sin el Sol explícito; partículas sin masa al final del arreglo."""
    gm: np.ndarray
    nombres: tuple[str, ...]

    def incluir_sol(self, estado):
        """Transforma (..., cuerpos_sin_sol, 3) a (..., cuerpos_con_sol, 3)."""
        estado = np.asarray(estado, dtype=float)
        if estado.shape[-2:] != (len(self.nombres)-1, 3):
            raise ValueError("Dimensiones del estado incompatibles con el sistema")
        n = len(self.gm)-1
        sol = -np.einsum("i,...ij->...j", self.gm[1:]/self.gm[0],
                         estado[..., :n, :])
        return np.concatenate((sol[..., None, :], estado), axis=-2)

    def fuerza(self, estado):
        """Aceleraciones para una o varias épocas/nodos de colocación.

        Sólo los cuerpos masivos son fuentes de fuerza: memoria O(N*M)
        con M=10 y N=cuerpos integrados. Sin bucles sobre cuerpos ni épocas.
        """
        r = self.incluir_sol(estado)
        fuentes = r[..., :len(self.gm), :]
        dif = fuentes[..., None, :, :] - r[..., 1:, None, :]
        d2 = np.einsum("...i,...i->...", dif, dif)
        # Excluir exclusivamente las interacciones de un cuerpo consigo mismo.
        i = np.arange(len(self.gm)-1)
        d2[..., i, i+1] = np.inf
        if np.any(d2 == 0):
            raise FloatingPointError("Colisión puntual: aceleración singular")
        return np.einsum("...ij,...ijk,j->...ik", d2**(-1.5), dif, self.gm)

    def energia(self, pos, vel):
        """Energía por unidad de 1/G, excluyendo partículas de prueba."""
        r = self.incluir_sol(pos)[..., :len(self.gm), :]
        v = self.incluir_sol(vel)[..., :len(self.gm), :]
        i,j = np.triu_indices(len(self.gm), 1)
        cin = .5*np.einsum("i,...ij,...ij->...", self.gm, v, v)
        pot = -np.sum(self.gm[i]*self.gm[j] /
                      np.linalg.norm(r[..., i, :]-r[..., j, :], axis=-1), axis=-1)
        return cin+pot

    def momento_angular(self, pos, vel):
        r = self.incluir_sol(pos)[..., :len(self.gm), :]
        v = self.incluir_sol(vel)[..., :len(self.gm), :]
        return np.einsum("i,...ij->...j", self.gm, np.cross(r,v))


def sistema(nombres_menores=()):
    """Devuelve el modelo y las condiciones iniciales de los planetas."""
    return Sistema(GM.copy(), NOMBRES+tuple(nombres_menores)), _POS.copy(), _VEL.copy(), EPOCA_INICIAL
