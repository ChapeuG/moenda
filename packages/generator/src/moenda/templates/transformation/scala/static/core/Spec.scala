package pipeline.core

import org.apache.spark.sql.types.DataType

/**
 * Uma coluna da origem e como ela chega na camada tratada.
 * cast: Some("default") (regra por tipo), Some("format") (usa sourceFormat),
 * Some("centavos") (inteiro em centavos dividido por 100) ou None (mantém como veio).
 */
final case class ColumnSpec(
    source: String,
    target: String,
    dataType: DataType,
    comment: String,
    encrypted: Boolean = false,
    sourceFormat: Option[String] = None,
    cast: Option[String] = Some("default"))

/** Pedaço de uma coluna de texto de largura fixa que vira coluna própria (posições a partir de 1). */
final case class SliceSpec(
    parent: String,
    target: String,
    start: Int,
    length: Int,
    dataType: DataType,
    comment: String,
    cast: Option[String] = Some("default"))

/**
 * Consulta a uma tabela Delta pequena (de apoio) para trazer colunas extras.
 * on: coluna na tabela de apoio -> coluna na principal; bring: coluna na de apoio -> nome na principal.
 */
final case class LookupSpec(
    path: String,
    on: Map[String, String],
    bring: Map[String, String],
    fixed: Map[String, String] = Map.empty,
    how: String = "left",
    enabled: Boolean = true)

/** Base das definições de tabela geradas em tables/<tabela>/<Tabela>Table.scala. */
trait TableSpec {
  def name: String
  def database: String
  def comment: String = ""
  def columns: Seq[ColumnSpec]
  def slices: Seq[SliceSpec] = Seq.empty
  def lookups: Seq[LookupSpec] = Seq.empty
  def keys: Seq[String]
  def partitions: Seq[String]
  /** Coluna que decide qual linha fica quando a mesma chave aparece mais de uma vez (a maior vence). */
  def orderBy: String
  /** Comentários das colunas que não estão em columns (partições e colunas de controle). */
  def otherComments: Map[String, String] = Map.empty
  /** Bytes por linha, estimados pelo gerador, para calcular o tamanho dos arquivos na primeira carga. */
  def rowBytes: Int = 256

  def sourceColumns: Seq[String] = columns.map(_.source)
  def renames: Map[String, String] = columns.map(c => c.source -> c.target).toMap
  def comments: Map[String, String] =
    columns.map(c => c.target -> c.comment).toMap ++ slices.map(s => s.target -> s.comment).toMap ++ otherComments
  def qualifiedName(db: Option[String] = None): String = s"${db.getOrElse(database)}.$name"
}
