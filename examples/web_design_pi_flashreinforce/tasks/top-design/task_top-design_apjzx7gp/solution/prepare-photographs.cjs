const fs = require('node:fs/promises');
const path = require('node:path');
const {createRequire} = require('node:module');
const project = process.argv[2];
const sharp = createRequire(path.join(project,'package.json'))('sharp');
sharp.concurrency(2);
(async () => {
 const records = JSON.parse(await fs.readFile(path.join(project,'src/photos.json')));
 const destination = path.join(project,'public/images');
 await fs.mkdir(destination,{recursive:true});
 for (const photo of records) {
  for (const width of [480,800,1280,1920,2560].filter(w=>w<=photo.width)) {
   const input = path.join(project,'public',photo.file);
   const name = path.join(destination,`${photo.id}-${width}`);
   await sharp(input).resize({width}).avif({quality:52,effort:3}).toFile(name+'.avif');
   await sharp(input).resize({width}).webp({quality:80}).toFile(name+'.webp');
   await sharp(input).resize({width}).jpeg({quality:82,mozjpeg:true}).toFile(name+'.jpg');
  }
 }
 console.log('Prepared responsive exhibition photographs.');
})().catch(error=>{console.error(error);process.exitCode=1;});
