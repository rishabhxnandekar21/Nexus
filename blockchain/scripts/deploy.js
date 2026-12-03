const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

async function main() {
  const AuditRegistry = await hre.ethers.getContractFactory("AuditRegistry");
  const contract = await AuditRegistry.deploy();
  await contract.waitForDeployment();
  const address = await contract.getAddress();

  const out = {
    address,
    network: hre.network.name,
    deployedAt: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(__dirname, "..", "deployed.json"), JSON.stringify(out, null, 2));
  console.log("AuditRegistry deployed to:", address);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
