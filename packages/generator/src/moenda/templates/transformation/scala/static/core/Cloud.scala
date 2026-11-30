package pipeline.core

import com.amazonaws.services.secretsmanager.AWSSecretsManagerClientBuilder
import com.amazonaws.services.secretsmanager.model.GetSecretValueRequest
import com.amazonaws.services.sqs.AmazonSQSClientBuilder
import com.amazonaws.services.sqs.model.GetQueueUrlRequest

import java.time.Instant

/** Tudo o que fala com a AWS fora do Spark: segredos, aviso de falha e caminhos no S3. */
object Cloud {

  private def region(arn: String): String = arn.split(":")(3)

  def readSecret(secretArn: String): String = {
    val client = AWSSecretsManagerClientBuilder.standard().withRegion(region(secretArn)).build()
    client.getSecretValue(new GetSecretValueRequest().withSecretId(secretArn)).getSecretString
  }

  /** Publica o JSON na fila SQS do ARN, com o horário do envio. */
  def notify(queueArn: String, fields: Map[String, String]): Unit = {
    val parts = queueArn.split(":")
    val client = AmazonSQSClientBuilder.standard().withRegion(parts(3)).build()
    val url = client.getQueueUrl(new GetQueueUrlRequest(parts(5)).withQueueOwnerAWSAccountId(parts(4))).getQueueUrl
    client.sendMessage(url, Json.obj(fields + ("sent_at" -> Instant.now().toString)))
  }

  /** Raiz do bucket a partir do destino da tabela: s3://b/a/b/c -> s3://b. */
  def basePath(outputUri: String): String = {
    val trimmed = outputUri.stripSuffix("/")
    val cut = trimmed.indexOf("://")
    val parts = if (cut < 0) Array.empty[String] else trimmed.substring(cut + 3).split("/")
    if (parts.length < 4)
      throw new IllegalArgumentException(s"--output_uri deve ser s3://<bucket>/<area>/<dataset>/<tabela>: $outputUri")
    trimmed.substring(0, cut + 3) + parts.dropRight(3).mkString("/")
  }

  def joinPath(root: String, parts: String*): String =
    (root.stripSuffix("/") +: parts.map(_.stripPrefix("/").stripSuffix("/"))).mkString("/")
}

/** JSON mínimo para mensagens planas (sem dependência extra). */
object Json {
  private def quote(s: String): String =
    "\"" + s.flatMap {
      case '"'  => "\\\""
      case '\\' => "\\\\"
      case '\n' => "\\n"
      case '\r' => "\\r"
      case '\t' => "\\t"
      case c if c < ' ' => f"\\u${c.toInt}%04x"
      case c    => c.toString
    } + "\""

  def obj(fields: Map[String, String]): String =
    fields.toSeq.sortBy(_._1).map { case (k, v) => s"${quote(k)}: ${quote(v)}" }.mkString("{", ", ", "}")
}
