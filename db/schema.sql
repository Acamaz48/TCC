-- Schema de telemetria de fadiga (redesenhado a partir de emocao.sql do repo antigo).
-- Apenas índices numéricos — nenhum dado biométrico bruto (LGPD / privacy by design).
CREATE DATABASE IF NOT EXISTS fadiga CHARACTER SET utf8mb4;
USE fadiga;

CREATE TABLE IF NOT EXISTS telemetria_fadiga (
    id INT AUTO_INCREMENT PRIMARY KEY,
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sessao_id VARCHAR(16) NOT NULL,
    ear FLOAT,
    mar FLOAT,
    perclos_pct FLOAT,
    piscadas_por_min INT,
    bocejos_total INT,
    microsono TINYINT(1),
    pitch FLOAT,
    roll FLOAT,
    latencia_ms FLOAT,
    -- Brilho médio do frame (0-255), medido pelo HUD. Registra a condição de
    -- iluminação de cada amostra, permitindo comparar o desempenho em
    -- 300-500 lux contra 100-150 lux conforme a metodologia.
    brilho_medio FLOAT,
    -- PERCLOS P80 (Wierwille/FHWA): fração do tempo com abertura ocular < 20%.
    -- Coexiste com perclos_pct (versão por limiar) para comparação na monografia.
    perclos_p80 FLOAT,
    -- Índice de Fadiga composto 0-100 e seu nível textual.
    indice_fadiga FLOAT,
    indice_nivel VARCHAR(12),
    -- Qualidade do sinal no intervalo e quanto se descartou por sinal ruim.
    qualidade_media FLOAT,
    pct_frames_descartados FLOAT,
    -- Desvio da duração de piscada em relação ao histórico do próprio usuário.
    desvio_piscada_pct FLOAT,
    -- Apelido do perfil. NÃO é dado pessoal: é escolhido pelo usuário e não
    -- permite identificá-lo fora deste sistema (LGPD).
    usuario VARCHAR(40),
    -- Versão do formato, para leitores saberem quais colunas esperar.
    schema_versao INT,
    INDEX idx_sessao (sessao_id),
    INDEX idx_usuario (usuario)
);

-- Migrações (rodar uma vez, na ordem, em bancos já existentes):
-- v1 -> v2:
-- ALTER TABLE telemetria_fadiga ADD COLUMN brilho_medio FLOAT AFTER latencia_ms;
-- v2 -> v3:
-- ALTER TABLE telemetria_fadiga
--   ADD COLUMN perclos_p80 FLOAT,
--   ADD COLUMN indice_fadiga FLOAT,
--   ADD COLUMN indice_nivel VARCHAR(12),
--   ADD COLUMN qualidade_media FLOAT,
--   ADD COLUMN pct_frames_descartados FLOAT,
--   ADD COLUMN desvio_piscada_pct FLOAT,
--   ADD COLUMN usuario VARCHAR(40),
--   ADD COLUMN schema_versao INT,
--   ADD INDEX idx_usuario (usuario);

-- Consultas úteis para o capítulo de resultados:
-- SELECT sessao_id, AVG(latencia_ms), MAX(latencia_ms) FROM telemetria_fadiga GROUP BY sessao_id;
-- SELECT sessao_id, AVG(perclos_pct), SUM(microsono) FROM telemetria_fadiga GROUP BY sessao_id;
-- Desempenho por faixa de iluminação:
-- SELECT CASE WHEN brilho_medio < 80 THEN 'BAIXA'
--             WHEN brilho_medio <= 180 THEN 'ADEQUADA' ELSE 'ALTA' END AS luz,
--        COUNT(*), AVG(perclos_pct), AVG(piscadas_por_min), SUM(microsono)
--   FROM telemetria_fadiga GROUP BY luz;
