// Executado pelo MongoDB só na primeira inicialização (volume vazio).
// Cria um usuário por serviço no banco "manutencao", com o mínimo de permissões.
const fs = require("fs");
const senha = (nome) => fs.readFileSync(`/run/secrets/${nome}`, "utf8").trim();
const banco = db.getSiblingDB("manutencao");

banco.createUser({ user: "ingestao",   pwd: senha("mongo_ingestao"),   roles: [{ role: "readWrite", db: "manutencao" }] });
banco.createUser({ user: "treino",     pwd: senha("mongo_treino"),     roles: [{ role: "readWrite", db: "manutencao" }] });
banco.createUser({ user: "inferencia", pwd: senha("mongo_inferencia"), roles: [{ role: "readWrite", db: "manutencao" }] });
banco.createUser({ user: "dashboard",  pwd: senha("mongo_dashboard"),  roles: [{ role: "read",      db: "manutencao" }] });
print("Usuários do banco 'manutencao' criados.");
