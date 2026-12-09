// 一次性生成 Sparkle EdDSA 签名密钥（只运行一次，勿重复生成）。
//
//   swift scripts/generate-sparkle-key.swift
//
// 输出两项：
//   - SUPublicEDKey：写入 menuapp/Info.plist；
//   - SPARKLE_ED_PRIVATE_KEY：写入 GitHub 仓库 Secrets，供 CI 签名更新包。
//
// 私钥就是 32 字节 seed 的 base64，和 Sparkle 的 --ed-key-file 格式一致。
// 生成后请立刻保存到 GitHub Secrets，不要提交、不要贴到聊天里。

import CryptoKit
import Foundation

let key = Curve25519.Signing.PrivateKey()
let publicKey = key.publicKey.rawRepresentation.base64EncodedString()
let privateKey = key.rawRepresentation.base64EncodedString()

print("SUPublicEDKey:")
print(publicKey)
print("")
print("SPARKLE_ED_PRIVATE_KEY（GitHub Secrets）:")
print(privateKey)
