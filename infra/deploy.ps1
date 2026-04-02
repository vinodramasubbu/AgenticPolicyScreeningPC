param(
  [Parameter(Mandatory = $true)]
  [string]$SubscriptionId,

  [Parameter(Mandatory = $true)]
  [string]$ResourceGroupName,

  [Parameter(Mandatory = $false)]
  [string]$Location = 'eastus2',

  [Parameter(Mandatory = $false)]
  [string]$ParametersFile = './main.parameters.json'
)

$ErrorActionPreference = 'Stop'

Write-Host 'Setting Azure subscription context...'
az account set --subscription $SubscriptionId

Write-Host "Ensuring resource group '$ResourceGroupName' exists in $Location..."
az group create --name $ResourceGroupName --location $Location | Out-Null

Write-Host 'Running Bicep deployment...'
az deployment group create `
  --resource-group $ResourceGroupName `
  --template-file ./main.bicep `
  --parameters $ParametersFile

Write-Host 'Deployment completed.'
