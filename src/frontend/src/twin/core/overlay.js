// Ponte entre a cena 3D e a camada de rótulos em DOM (selos de alerta, dica no hover).
// Os rótulos NÃO são <Html> do drei (1 root React por rótulo, que quebra ao desmontar durante
// o render): a cena só publica aqui a câmera e o ponto de ancoragem de cada peça, e a
// TagLayer projeta esses pontos para a tela a cada quadro.

/** Câmera e tamanho do canvas atuais (atualizados por <ViewExport/> dentro do Canvas). */
export const viewState = { camera: null, w: 0, h: 0 };

/** id da peça -> { obj: Object3D da peça, local: Vector3 (topo da peça, no espaço do obj) }. */
export const partAnchors = new Map();

/** Comandos da câmera para a interface (zoom, vistas). Preenchido pelo CameraRig. */
export const camApi = { current: null };
