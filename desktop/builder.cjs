const {targets} = require('./updates.cjs');
module.exports = {
  appId: 'io.github.jimohuaxue.pixnix',
  productName: 'Pixnix',
  electronVersion: require('./package.json').devDependencies.electron,
  ...(process.env.PIXNIX_ELECTRON_ZIP ? {electronDist: process.env.PIXNIX_ELECTRON_ZIP} : {}),
  directories: {output:'out'},
  files: ['main.cjs', 'preload.cjs', 'updates.cjs', 'package.json'],
  extraResources: [{from:'runtime',to:'runtime',filter:['**/*','!**/__pycache__/**','!**/*.pyc']}],
  npmRebuild: false,
  asar: true,
  publish: null,
  win: {target:'nsis', icon:'icon.ico', artifactName:targets['win32-x64']},
  nsis: {oneClick:true, perMachine:false, differentialPackage:false, deleteAppDataOnUninstall:false},
  linux: {target:'AppImage', icon:'icon.png', category:'Office', executableName:'pixnix', artifactName:targets['linux-x64']},
  mac: {target:'pkg', identity:'-', hardenedRuntime:false, icon:'icon.icns', category:'public.app-category.productivity',
    artifactName:targets[`darwin-${process.arch}`]},
};
