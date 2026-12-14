## Approach

Attach one stderr handler at INFO and stop propagation to avoid duplicate output. Preserve middleware response semantics and let each probe return its borrowed connection to the shared pool.
