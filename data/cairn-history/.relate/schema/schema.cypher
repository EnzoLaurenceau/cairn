CREATE VECTOR INDEX `dec_emb` FOR (n:`Decision`) ON (n.`emb`) OPTIONS {indexConfig: {`vector.default_search_expansion_factor`: 3.0,`vector.dimensions`: 64,`vector.hnsw.ef_construction`: 100,`vector.hnsw.m`: 16,`vector.quantization.type`: 'BINARY',`vector.similarity_function`: 'COSINE'}};
CREATE VECTOR INDEX `ev_emb` FOR (n:`Evidence`) ON (n.`emb`) OPTIONS {indexConfig: {`vector.default_search_expansion_factor`: 3.0,`vector.dimensions`: 64,`vector.hnsw.ef_construction`: 100,`vector.hnsw.m`: 16,`vector.quantization.type`: 'BINARY',`vector.similarity_function`: 'COSINE'}};
CREATE CONSTRAINT `agent_id` FOR (n:`Agent`) REQUIRE (n.`id`) IS UNIQUE;
CREATE CONSTRAINT `artifact_path` FOR (n:`Artifact`) REQUIRE (n.`path`) IS UNIQUE;
CREATE CONSTRAINT `decision_id` FOR (n:`Decision`) REQUIRE (n.`id`) IS UNIQUE;
CREATE CONSTRAINT `evidence_id` FOR (n:`Evidence`) REQUIRE (n.`id`) IS UNIQUE;
CREATE CONSTRAINT `run_id` FOR (n:`Run`) REQUIRE (n.`id`) IS UNIQUE;
CREATE CONSTRAINT `task_id` FOR (n:`Task`) REQUIRE (n.`id`) IS UNIQUE;
