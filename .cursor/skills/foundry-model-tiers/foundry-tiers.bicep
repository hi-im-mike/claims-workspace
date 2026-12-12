// Foundry resource + project + small/medium/large/embedding deployments for Claims Workbench.
// Reference only: do not deploy without the user's subscription details and approval.
// Check model versions and Data Zone availability for the chosen region before deploying:
//   az cognitiveservices model list -l <region> --query "[?model.name=='gpt-6.1-terra']"

targetScope = 'resourceGroup'

@description('Foundry (AI Services) account name. Becomes the <name>.services.ai.azure.com subdomain.')
param foundryName string

@description('Foundry project name.')
param projectName string = 'claims-workbench'

@description('Region. All four models must be offered as Data Zone Standard here. eastus2 lacks gpt-6.1-terra as of Dec 2026.')
param location string = 'eastus'

@description('DataZoneStandard keeps inference inside the US data zone. GlobalStandard is cheaper but can process anywhere.')
@allowed(['DataZoneStandard', 'GlobalStandard'])
param skuName string = 'DataZoneStandard'

@description('Disable public network access once private endpoints exist.')
param publicNetworkAccess string = 'Enabled'

@description('true allows only Entra tokens (FOUNDRY_AUTH=entra). Set false to allow API keys (FOUNDRY_AUTH=key).')
param disableLocalAuth bool = true

param tiers array = [
  { name: 'tier-small',  model: 'gpt-6-luna',             version: '2026-09-22', capacity: 100 }
  { name: 'tier-medium', model: 'gpt-6.1-terra',          version: '2026-10-26', capacity: 100 }
  { name: 'tier-large',  model: 'gpt-6.2-sol',            version: '2026-11-17', capacity: 30 }
  { name: 'embed',       model: 'text-embedding-3-small', version: '1',          capacity: 100 }
]

resource foundry 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: foundryName
  location: location
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: foundryName
    allowProjectManagement: true
    disableLocalAuth: disableLocalAuth
    publicNetworkAccess: publicNetworkAccess
  }
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: foundry
  name: projectName
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {}
}

// Deployments on one account must be created one at a time.
@batchSize(1)
resource deployments 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = [for t in tiers: {
  parent: foundry
  name: t.name
  sku: {
    name: skuName
    capacity: t.capacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: t.model
      version: t.version
    }
    versionUpgradeOption: 'NoAutoUpgrade'
    raiPolicyName: 'Microsoft.DefaultV2'
  }
}]

output foundryEndpoint string = 'https://${foundryName}.services.ai.azure.com'
output projectEndpoint string = 'https://${foundryName}.services.ai.azure.com/api/projects/${projectName}'
output deploymentNames array = [for t in tiers: t.name]
