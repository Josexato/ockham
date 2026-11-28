# Ockham

Servidor personal, abierto y auditable, que le da a la app [Navaja](https://github.com/Josexato/navaja) lo que un
teléfono no puede hacer solo: procesamiento pesado con IA y un lugar donde guardar las capturas.

El nombre viene de la navaja de Ockham: entre varias explicaciones, preferir la que necesita menos supuestos. Es la
regla de diseño (no agregar nada que no haga falta) y también lo que el servidor devuelve: no sólo un resultado, sino
las alternativas que consideró, los supuestos de cada una y por qué eligió la que eligió.

**Estado: diseño. Todavía no hay código.**

## Qué hay aquí

| Carpeta | Contenido |
|---|---|
| `docs/ARQUITECTURA.md` | La arquitectura, con lo investigado, las fuentes y las pasadas de revisión. |
| `docs/diagramas/` | El diagrama de arquitectura (`.gag` editable con AlmaGag, y `.svg`). |

Lo que vendrá: el protocolo escrito (OpenAPI), el servicio, el despliegue (cloud-init y guía) y una prueba de
conformidad para comprobar que una instalación cumple el protocolo.

## Decidido

- Una sola app: Navaja, con un interruptor que activa Ockham. Apagado, Navaja no se conecta a nada.
- El servidor corre en Docker sobre una máquina virtual.
- Varios usuarios, cada uno con sus teléfonos y sus datos.
- Las recetas (qué trabajos puede lanzar el servidor) son archivos del servidor: el teléfono elige una, no manda código.
- Las llaves de las plataformas de IA nunca llegan al teléfono.
- Ningún secreto en este repositorio: las claves se generan en el servidor.

## En discusión

- Si el servidor se monta sobre Supabase autoalojado (usuarios, JWT, archivos y PostgreSQL ya resueltos) o como un
  servicio mínimo propio. `docs/ARQUITECTURA.md` describe todavía la variante mínima de un solo dueño.
- Si el registro de usuarios es abierto o por invitación.
- La licencia del proyecto.
