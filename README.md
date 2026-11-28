# Ockham

Servidor personal, abierto y auditable, que le da a la app [Navaja](https://github.com/Josexato/navaja) lo que un
teléfono no puede hacer solo: procesamiento pesado con IA y un lugar donde guardar las capturas.

El nombre viene de la navaja de Ockham: entre varias explicaciones, preferir la que necesita menos supuestos. Es la
regla de diseño (no agregar nada que no haga falta) y también lo que el servidor devuelve: no sólo un resultado, sino
las alternativas que consideró, los supuestos de cada una y por qué eligió la que eligió.

**Estado:** la base del servidor está escrita y probada en una máquina de desarrollo; falta probarla en un servidor
real. El servicio Ockham (recetas, trabajos, plataformas de IA) todavía es diseño.

## Qué hay aquí

| Carpeta | Contenido |
|---|---|
| [`despliegue/`](despliegue/) | Cómo levantar un servidor: guía, cloud-init, instalador, verificación y prueba de punta a punta. |
| [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md) | La arquitectura, con lo investigado, las fuentes y cómo se llegó a ella. |
| [`docs/diagramas/`](docs/diagramas/) | El diagrama de arquitectura (`.gag` editable con AlmaGag, y `.svg`). |

## Qué hace hoy un servidor recién instalado

- Usuarios **por invitación**: el registro abierto está cerrado.
- Sesiones con **JWT** de 15 minutos y renovación que rota en cada uso.
- **Archivos** de hasta 2 GB con subida reanudable; cada usuario sólo ve su carpeta.
- **HTTPS** con certificado que se renueva solo. Desde internet se ven sólo los puertos 80 y 443.
- Ningún secreto en este repositorio: las claves se generan en el servidor.

Se monta sobre [Supabase](https://github.com/supabase/supabase) autoalojado, fijado en una versión y recortado a los
servicios que se usan.

## Lo que falta

- El servicio Ockham: perfil y capacidades de cada usuario, recetas, cola de trabajos, auditoría, y la conexión con
  plataformas de IA.
- El módulo de Ockham dentro de Navaja.

## Licencia

[GNU Affero General Public License, versión 3](LICENSE) (AGPL-3.0).

En corto: se puede usar, estudiar, modificar y redistribuir. Quien lo modifique y lo ofrezca como servicio en una
red tiene que publicar sus cambios bajo la misma licencia. Así toda instalación de Ockham sigue siendo auditable.

Ockham no incluye el código de Supabase: el instalador lo baja de su repositorio oficial, donde se distribuye bajo
Apache 2.0.
