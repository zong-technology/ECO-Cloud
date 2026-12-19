# ECO Cloud 开发入口
先读 CURRENT_STATE.md、ARCHITECTURE.md 和 FEATURE_MATRIX.md。对上游代码遵循 manifests/upstream.json 锁定版本的 ECO 与 DeskBox 仓库指引和通用开发规范。旧库只读。独立模块按上游通用规范分工并行，分别实测，主线做跨边界集成验收。
所有云操作经显式授权，产品间通过版本化契约联动。测试只使用临时目录、隔离数据库、合成文件与模拟供应商。任何硬件放行须有对应实物资料。
